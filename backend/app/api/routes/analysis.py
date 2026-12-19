"""Technical analysis over real candles, plus the audit trail of what was reported.

Detections are pattern observations, never trading signals: every response carries the
disclaimer, and every detection names its invalidating conditions."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_db, require_owner
from app.domain import Timeframe
from app.marketdata.service import AllSourcesFailed, CandleService, ChartData, NoSource
from app.persistence.models import DetectionRow, Instrument
from app.ta.engine import (
    DEFAULT_MODULES,
    MODULES,
    WINDOW_DEPENDENT_KINDS,
    Analysis,
    analyze,
    parse_indicator,
)
from app.ta.model import DISCLAIMER, ENGINE_VERSION, Detection

router = APIRouter(prefix="/api", tags=["analysis"], dependencies=[Depends(require_owner)])

MAX_ANALYSIS_BARS = 1500
#: Only detections computed from real market data are written to the audit trail.
AUDITED_FEEDS = {"realtime", "delayed", "historical"}


def _csv(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _series(times: list[datetime], values: list[float | None]) -> list[dict[str, Any]]:
    return [{"t": int(t.timestamp()), "v": v} for t, v in zip(times, values, strict=True)
            if v is not None]


def analysis_json(a: Analysis, data: ChartData) -> dict[str, Any]:
    p = data.provenance
    return {
        "symbol": a.symbol, "timeframe": a.timeframe, "kind": "analysis",
        "engine_version": a.engine_version, "modules": a.modules, "params": a.params,
        "bars_used": a.bars_used,
        "first_bar": a.first_bar.isoformat() if a.first_bar else None,
        "last_closed_bar": a.last_closed_bar.isoformat() if a.last_closed_bar else None,
        "provenance": {"source": p.source, "feed_class": p.feed_class.value,
                       "delay_seconds": p.delay_seconds, "as_of": p.as_of.isoformat(),
                       "note": p.note},
        "derived_from": data.derived_from.value if data.derived_from else None,
        "indicators": {key: {comp: _series(a.times, vals) for comp, vals in comps.items()}
                       for key, comps in a.indicators.items()},
        "detections": [d.model_dump(mode="json") | {
            "initial_status": (d.initial_status or d.status).value,
            "window_dependent": d.kind in WINDOW_DEPENDENT_KINDS} for d in a.detections],
        "notes": a.notes, "disclaimer": a.disclaimer,
    }


async def record_detections(sm: async_sessionmaker[AsyncSession], instrument_id: int,
                            dets: list[Detection], *, source: str, feed_class: str) -> int:
    """Upsert into the audit table. The first sighting is kept; status moves are timestamped."""
    if not dets or feed_class not in AUDITED_FEEDS:
        return 0
    rows = []
    for d in dets:
        j = d.model_dump(mode="json")
        rows.append({
            "id": d.id, "instrument_id": instrument_id, "timeframe": d.timeframe,
            "kind": d.kind.value, "direction": d.direction.value, "formed_at": d.formed_at,
            "detected_at": d.detected_at, "status": d.status.value, "levels": j["levels"],
            "invalidation": d.invalidation, "invalidation_level": d.invalidation_level,
            "explanation": d.explanation, "params": j["params"], "history": j["history"],
            "engine_version": ENGINE_VERSION, "source": source, "feed_class": feed_class})
    async with sm() as db:
        for i in range(0, len(rows), 500):
            stmt = insert(DetectionRow).values(rows[i:i + 500])
            ex = stmt.excluded
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_={
                "status": ex.status, "levels": ex.levels, "history": ex.history,
                "invalidation_level": ex.invalidation_level, "explanation": ex.explanation,
                "engine_version": ex.engine_version, "source": ex.source,
                "feed_class": ex.feed_class, "last_seen_at": ex.last_seen_at,
                "status_changed_at": case(
                    (DetectionRow.status != ex.status, ex.status_changed_at),
                    else_=DetectionRow.status_changed_at),
            })
            await db.execute(stmt)
        await db.commit()
    return len(rows)


@router.get("/analysis", response_model=None)
async def analysis(request: Request, symbol: str = Query(max_length=32),
                   tf: Timeframe = Timeframe.M15,
                   limit: int = Query(default=500, ge=60, le=MAX_ANALYSIS_BARS),
                   modules: str | None = Query(default=None, max_length=300),
                   indicators: str | None = Query(default=None, max_length=300),
                   db: AsyncSession = Depends(get_db)) -> dict[str, Any] | JSONResponse:
    mods = _csv(modules) if modules is not None else list(DEFAULT_MODULES)
    if bad := sorted(set(mods) - set(MODULES)):
        raise HTTPException(422, f"unknown modules {bad}; known: {list(MODULES)}")
    try:
        specs = [parse_indicator(s) for s in _csv(indicators)][:12]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    inst = await db.scalar(select(Instrument).where(Instrument.symbol == symbol))
    if inst is None:
        raise HTTPException(404, f"unknown instrument {symbol!r}")
    svc: CandleService = request.app.state.candles
    base = {"symbol": symbol, "timeframe": tf.value, "detections": [], "indicators": {},
            "disclaimer": DISCLAIMER, "engine_version": ENGINE_VERSION}
    try:
        data = await svc.get(symbol, tf, limit)
    except NoSource as exc:
        return {**base, "kind": "unavailable", "reason": exc.reason,
                "mapped_sources": exc.mapped, "proxies": exc.proxies}
    except AllSourcesFailed as exc:
        return JSONResponse(status_code=502, content={
            "detail": "All data sources failed; nothing analysed rather than a guess.",
            "attempts": exc.attempts})
    if data.kind != "candles":
        return {**base, "kind": "unavailable",
                "reason": "This instrument is a line series (one value per period), not OHLC "
                          "candles, so candle patterns cannot be detected on it.",
                "mapped_sources": [], "proxies": []}
    a = await asyncio.to_thread(analyze, data.candles, symbol=symbol, timeframe=tf,
                                asset_class=inst.asset_class, modules=mods, indicators=specs)
    if data.gaps:
        a.notes.append(f"{len(data.gaps)} gap(s) with no trades in this window; patterns "
                       "spanning a gap are computed as if the bars were adjacent.")
    a.notes.extend(data.notes)
    out = analysis_json(a, data)
    out["recorded"] = await record_detections(
        request.app.state.sessionmaker, inst.id, a.detections,
        source=data.provenance.source, feed_class=data.provenance.feed_class.value)
    return out


def _row_json(r: DetectionRow, symbol: str) -> dict[str, Any]:
    return {"id": r.id, "symbol": symbol, "timeframe": r.timeframe, "kind": r.kind,
            "direction": r.direction, "formed_at": r.formed_at.isoformat(),
            "detected_at": r.detected_at.isoformat(), "status": r.status,
            "levels": r.levels, "invalidation": r.invalidation,
            "invalidation_level": None if r.invalidation_level is None
            else str(r.invalidation_level),
            "explanation": r.explanation, "params": r.params, "history": r.history,
            "engine_version": r.engine_version, "source": r.source, "feed_class": r.feed_class,
            "first_seen_at": r.first_seen_at.isoformat(),
            "last_seen_at": r.last_seen_at.isoformat(),
            "status_changed_at": r.status_changed_at.isoformat(), "disclaimer": DISCLAIMER}


@router.get("/detections")
async def detections(symbol: str | None = Query(default=None, max_length=32),
                     tf: Timeframe | None = None,
                     kind: str | None = Query(default=None, max_length=32),
                     status: str | None = Query(default=None, max_length=12),
                     limit: int = Query(default=100, ge=1, le=500),
                     db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    q = select(DetectionRow, Instrument.symbol).join(
        Instrument, Instrument.id == DetectionRow.instrument_id)
    if symbol:
        q = q.where(Instrument.symbol == symbol)
    if tf:
        q = q.where(DetectionRow.timeframe == tf.value)
    if kind:
        q = q.where(DetectionRow.kind == kind)
    if status:
        q = q.where(DetectionRow.status == status)
    q = q.order_by(DetectionRow.detected_at.desc(), DetectionRow.id).limit(limit)
    rows = (await db.execute(q)).all()
    return {"detections": [_row_json(r, s) for r, s in rows], "disclaimer": DISCLAIMER}
