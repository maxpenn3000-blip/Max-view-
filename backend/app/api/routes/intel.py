"""Market snapshots (heatmap / screener), relationship statistics and cross-market confirmation."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_redis, require_owner
from app.domain import Timeframe
from app.intel.confirm import DISCLAIMER as CONFIRM_DISCLAIMER
from app.intel.confirm import relationship_table
from app.intel.graph import GRAPH_VERSION, group, related
from app.persistence.models import ConfirmationRun, DetectionRow, Instrument
from app.realtime import CHANNEL_COMMANDS
from app.services.confirmation import evaluate, fetch_series
from app.services.scanner import KEY_SNAPSHOTS, KEY_SNAPSHOTS_META

router = APIRouter(prefix="/api", tags=["intel"], dependencies=[Depends(require_owner)])


@router.get("/snapshots")
async def snapshots(request: Request, db: AsyncSession = Depends(get_db),
                    redis: Redis = Depends(get_redis)) -> dict[str, Any]:
    """Every instrument, with its latest snapshot or the reason it has none."""
    insts = (await db.scalars(select(Instrument).order_by(Instrument.symbol))).all()
    raw = await redis.hgetall(KEY_SNAPSHOTS)
    meta = await redis.get(KEY_SNAPSHOTS_META)
    svc = request.app.state.candles
    rows = []
    for i in insts:
        snap = json.loads(raw[i.symbol]) if i.symbol in raw else None
        if snap is None:
            if svc.sources_for(i):
                status, reason = "pending", "Waiting for the next scan."
            else:
                status = "no_source"
                reason = ("No connected data source serves this instrument yet."
                          if i.provider_symbols else "No free data source is mapped.")
            snap = {"status": status, "reason": reason}
        rows.append({"symbol": i.symbol, "name": i.name, "asset_class": i.asset_class,
                     "sector": i.sector, "proxies": list(i.proxies or []), **snap})
    return {"meta": json.loads(meta) if meta else None, "rows": rows}


@router.post("/snapshots/refresh", status_code=202)
async def refresh(redis: Redis = Depends(get_redis)) -> dict[str, str]:
    await redis.publish(CHANNEL_COMMANDS, json.dumps({"type": "scanner.run"}))
    return {"status": "requested"}


async def _instrument(db: AsyncSession, symbol: str) -> Instrument:
    inst = await db.scalar(select(Instrument).where(Instrument.symbol == symbol))
    if inst is None:
        raise HTTPException(404, f"unknown instrument {symbol!r}")
    return inst


@router.get("/relationships")
async def relationships(request: Request, symbol: str = Query(max_length=32),
                        tf: Timeframe = Timeframe.H4,
                        db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    await _instrument(db, symbol)
    svc = request.app.state.candles
    others = [s for s, _ in related(symbol)]
    sem = asyncio.Semaphore(4)

    async def one(sym: str):  # type: ignore[no-untyped-def]
        async with sem:
            return await fetch_series(svc, sym, tf)

    primary, *rest = await asyncio.gather(fetch_series(svc, symbol, tf), *(one(s) for s in others))
    rows = await asyncio.to_thread(
        relationship_table, symbol=symbol, step=tf.duration, as_of=datetime.now(UTC),
        primary=primary.series, related_data=dict(zip(others, rest, strict=True)))
    out = []
    for ev in rows:
        d = dataclasses.asdict(ev)
        if ev.stats:
            for k in ("window_start", "window_end"):
                d["stats"][k] = d["stats"][k].isoformat() if d["stats"][k] else None
        out.append(d)
    return {"symbol": symbol, "group": group(symbol), "timeframe": tf.value,
            "graph_version": GRAPH_VERSION, "primary_note": primary.note,
            "relationships": out, "disclaimer": CONFIRM_DISCLAIMER}


@router.get("/confirmation")
async def confirmation(request: Request, detection_id: str | None = Query(None, max_length=200),
                       symbol: str | None = Query(None, max_length=32),
                       tf: Timeframe | None = None,
                       direction: Literal["bullish", "bearish"] | None = None,
                       as_of: datetime | None = None,
                       db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Confirm a recorded detection (by id) or an ad-hoc case (symbol, tf, direction[, as_of])."""
    if detection_id:
        det = await db.get(DetectionRow, detection_id)
        if det is None:
            raise HTTPException(404, "unknown detection (it must have been reported first)")
        inst = await db.get(Instrument, det.instrument_id)
        assert inst is not None
        tf_, dir_, at = Timeframe(det.timeframe), det.direction, det.detected_at
    else:
        if not (symbol and tf and direction):
            raise HTTPException(422, "give detection_id, or symbol + tf + direction")
        inst = await _instrument(db, symbol)
        tf_, dir_, at = tf, direction, as_of or datetime.now(UTC)
        if at.tzinfo is None:
            raise HTTPException(422, "as_of must include a timezone")
    return await evaluate(request.app.state.candles, request.app.state.sessionmaker,
                          symbol=inst.symbol, tf=tf_, direction=dir_, as_of=at,
                          instrument_id=inst.id, detection_id=detection_id)


@router.get("/confirmations")
async def confirmations(detection_id: str | None = Query(None, max_length=200),
                        limit: int = Query(50, ge=1, le=200),
                        db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    q = select(ConfirmationRun).order_by(ConfirmationRun.created_at.desc()).limit(limit)
    if detection_id:
        q = q.where(ConfirmationRun.detection_id == detection_id)
    rows = (await db.scalars(q)).all()
    return {"runs": [{**r.result, "run_id": r.id, "created_at": r.created_at.isoformat(),
                      "detection_id": r.detection_id} for r in rows]}
