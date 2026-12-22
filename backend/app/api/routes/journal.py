"""Trade journal: one entry per paper trade (plus free-standing notes), with tags, setup,
rating and screenshots, and statistics grouped by tag, setup or symbol."""

from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_owner
from app.api.routes.paper import position_out
from app.journal import closed_trade, net_pnl
from app.journal.stats import compute
from app.persistence.models import (
    Instrument,
    JournalEntry,
    JournalImage,
    PaperAccount,
    PaperPosition,
)


async def _account_exists(request: Request) -> None:
    await request.app.state.risk.ensure_account()


router = APIRouter(prefix="/api/journal", tags=["journal"],
                   dependencies=[Depends(require_owner), Depends(_account_exists)])

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGES_PER_ENTRY = 12
MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


def sniff(data: bytes) -> str | None:
    """Image type from the bytes themselves; the client's Content-Type is not trusted."""
    for magic, ctype in MAGIC:
        if data.startswith(magic):
            return ctype
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class EntryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field("", max_length=200)
    body: str = Field("", max_length=20_000)
    setup: str | None = Field(default=None, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=20)
    rating: int | None = Field(default=None, ge=1, le=5)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for t in v:
            t = t.strip().lower()
            if not t:
                continue
            if len(t) > 40:
                raise ValueError("tags are at most 40 characters")
            if t not in out:
                out.append(t)
        return out


async def _account(db: AsyncSession) -> PaperAccount:
    acct = await db.scalar(select(PaperAccount).where(PaperAccount.status == "active"))
    if acct is None:
        raise HTTPException(409, "no active paper account")
    return acct


async def _images(db: AsyncSession, entry_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    if not entry_ids:
        return {}
    rows = (await db.execute(select(JournalImage.id, JournalImage.entry_id, JournalImage.size,
                                    JournalImage.content_type, JournalImage.caption,
                                    JournalImage.created_at)
                             .where(JournalImage.entry_id.in_(entry_ids))
                             .order_by(JournalImage.created_at))).all()
    out: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[r.entry_id].append({"id": str(r.id), "size": r.size, "content_type": r.content_type,
                                "caption": r.caption, "created_at": r.created_at,
                                "url": f"/api/journal/images/{r.id}"})
    return out


def entry_out(e: JournalEntry, images: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": e.id, "position_id": str(e.position_id) if e.position_id else None,
            "title": e.title, "body": e.body, "setup": e.setup, "tags": e.tags,
            "rating": e.rating, "created_at": e.created_at, "updated_at": e.updated_at,
            "images": images}


@router.get("")
async def list_journal(tag: str | None = Query(default=None, max_length=40),
                       symbol: str | None = Query(default=None, max_length=32),
                       outcome: Literal["win", "loss", "open"] | None = None,
                       q: str | None = Query(default=None, max_length=100),
                       limit: int = Query(200, ge=1, le=1000),
                       db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Every trade (with its entry if written) and every free-standing note, newest first."""
    acct = await _account(db)
    stmt = (select(PaperPosition, JournalEntry)
            .outerjoin(JournalEntry, JournalEntry.position_id == PaperPosition.id)
            .join(Instrument, Instrument.id == PaperPosition.instrument_id)
            .where(PaperPosition.account_id == acct.id))
    if symbol:
        stmt = stmt.where(Instrument.symbol == symbol)
    if tag:
        stmt = stmt.where(JournalEntry.tags.contains([tag.lower()]))
    if outcome == "open":
        stmt = stmt.where(PaperPosition.status == "open")
    elif outcome:
        net = PaperPosition.realized_pnl - PaperPosition.fees
        stmt = stmt.where(PaperPosition.status == "closed",
                          net > 0 if outcome == "win" else net < 0)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        stmt = stmt.where(or_(JournalEntry.title.ilike(like), JournalEntry.body.ilike(like),
                              JournalEntry.setup.ilike(like)))
    rows = (await db.execute(stmt.order_by(PaperPosition.opened_at.desc()).limit(limit))).all()
    notes: list[JournalEntry] = []
    if not symbol and not outcome:
        nstmt = select(JournalEntry).where(JournalEntry.account_id == acct.id,
                                           JournalEntry.position_id.is_(None))
        if tag:
            nstmt = nstmt.where(JournalEntry.tags.contains([tag.lower()]))
        if q:
            nstmt = nstmt.where(or_(JournalEntry.title.ilike(like),
                                    JournalEntry.body.ilike(like)))
        notes = list((await db.scalars(nstmt.order_by(JournalEntry.created_at.desc())
                                       .limit(limit))).all())
    ids = [e.id for _, e in rows if e is not None] + [n.id for n in notes]
    imgs = await _images(db, ids)
    trades = [{"position": position_out(p),
               "entry": entry_out(e, imgs.get(e.id, [])) if e else None} for p, e in rows]
    return {"trades": trades, "notes": [entry_out(n, imgs.get(n.id, [])) for n in notes]}


@router.put("/trade-notes/{position_id}")
async def upsert_trade_entry(position_id: uuid.UUID, body: EntryIn,
                             db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    acct = await _account(db)
    pos = await db.get(PaperPosition, position_id)
    if pos is None or pos.account_id != acct.id:
        raise HTTPException(404, "trade not found")
    e = await db.scalar(select(JournalEntry).where(JournalEntry.position_id == position_id))
    if e is None:
        e = JournalEntry(account_id=acct.id, position_id=position_id)
        db.add(e)
    for k, v in body.model_dump().items():
        setattr(e, k, v)
    await db.commit()
    await db.refresh(e)
    return entry_out(e, (await _images(db, [e.id])).get(e.id, []))


@router.post("/notes", status_code=201)
async def create_note(body: EntryIn, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    acct = await _account(db)
    e = JournalEntry(account_id=acct.id, **body.model_dump())
    db.add(e)
    await db.commit()
    await db.refresh(e)
    return entry_out(e, [])


async def _entry(db: AsyncSession, entry_id: int) -> JournalEntry:
    acct = await _account(db)
    e = await db.get(JournalEntry, entry_id)
    if e is None or e.account_id != acct.id:
        raise HTTPException(404, "journal entry not found")
    return e


@router.put("/entries/{entry_id}")
async def update_entry(entry_id: int, body: EntryIn,
                       db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    e = await _entry(db, entry_id)
    for k, v in body.model_dump().items():
        setattr(e, k, v)
    await db.commit()
    await db.refresh(e)
    return entry_out(e, (await _images(db, [e.id])).get(e.id, []))


@router.delete("/entries/{entry_id}", status_code=204)
async def delete_entry(entry_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    """Deletes the notes and screenshots; a trade itself is never deleted."""
    e = await _entry(db, entry_id)
    await db.delete(e)
    await db.commit()
    return Response(status_code=204)


@router.post("/entries/{entry_id}/images", status_code=201)
async def upload_image(entry_id: int, request: Request,
                       caption: str | None = Query(default=None, max_length=200),
                       db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Raw image bytes in the body (PNG, JPEG or WebP, at most 5 MB)."""
    e = await _entry(db, entry_id)
    n = await db.scalar(select(func.count()).select_from(JournalImage)
                        .where(JournalImage.entry_id == e.id))
    if (n or 0) >= MAX_IMAGES_PER_ENTRY:
        raise HTTPException(409, f"at most {MAX_IMAGES_PER_ENTRY} screenshots per entry")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "image larger than 5 MB")
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "image larger than 5 MB")
    data = bytes(buf)
    ctype = sniff(data)
    if ctype is None:
        raise HTTPException(415, "only PNG, JPEG or WebP images are accepted")
    img = JournalImage(entry_id=e.id, content_type=ctype, data=data, size=len(data),
                       sha256=hashlib.sha256(data).hexdigest(), caption=caption)
    db.add(img)
    await db.commit()
    return {"id": str(img.id), "size": img.size, "content_type": ctype, "caption": caption,
            "url": f"/api/journal/images/{img.id}"}


@router.get("/images/{image_id}")
async def get_image(image_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> Response:
    acct = await _account(db)
    img = await db.scalar(select(JournalImage).join(JournalEntry).where(
        JournalImage.id == image_id, JournalEntry.account_id == acct.id))
    if img is None:
        raise HTTPException(404, "image not found")
    return Response(img.data, media_type=img.content_type, headers={
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Content-Disposition": f'inline; filename="screenshot-{img.id}"',
        "Cache-Control": "private, max-age=3600"})


@router.delete("/images/{image_id}", status_code=204)
async def delete_image(image_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> Response:
    acct = await _account(db)
    img = await db.scalar(select(JournalImage).join(JournalEntry).where(
        JournalImage.id == image_id, JournalEntry.account_id == acct.id))
    if img is None:
        raise HTTPException(404, "image not found")
    await db.delete(img)
    await db.commit()
    return Response(status_code=204)


@router.get("/tags")
async def tags(db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    acct = await _account(db)
    rows = (await db.scalars(select(JournalEntry.tags).where(
        JournalEntry.account_id == acct.id))).all()
    counts: dict[str, int] = defaultdict(int)
    for ts in rows:
        for t in ts or []:
            counts[t] += 1
    return [{"tag": t, "count": c} for t, c in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


@router.get("/stats")
async def grouped_stats(group: Literal["tag", "setup", "symbol", "side"] = "tag",
                        db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    """Statistics per tag / setup / symbol / side over closed trades. A trade with several
    tags counts in each of them; untagged trades are grouped as "(none)"."""
    acct = await _account(db)
    rows = (await db.execute(
        select(PaperPosition, JournalEntry)
        .outerjoin(JournalEntry, JournalEntry.position_id == PaperPosition.id)
        .where(PaperPosition.account_id == acct.id, PaperPosition.status == "closed"))).all()
    groups: dict[str, list[PaperPosition]] = defaultdict(list)
    for p, e in rows:
        if group == "tag":
            keys = (e.tags if e and e.tags else ["(none)"])
        elif group == "setup":
            keys = [e.setup] if e and e.setup else ["(none)"]
        elif group == "symbol":
            keys = [p.instrument.symbol]
        else:
            keys = [p.side]
        for k in keys:
            groups[k].append(p)
    out = []
    for k, ps in groups.items():
        st = compute([closed_trade(p) for p in ps], [])
        out.append({"group": k, "trades": st.trades, "win_rate": _s(st.win_rate),
                    "net_pnl": _s(st.net_pnl), "expectancy": _s(st.expectancy),
                    "profit_factor": _s(st.profit_factor), "avg_r": _s(st.avg_r),
                    "best": _s(max((net_pnl(p) for p in ps), default=None))})
    out.sort(key=lambda r: -Decimal(r["net_pnl"] or 0))
    return out


def _s(v: Any) -> str | None:
    return None if v is None else str(v)
