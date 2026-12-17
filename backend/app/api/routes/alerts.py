"""Price alerts. Evaluated by the worker on real quotes only (see app.alerts)."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_redis, require_owner
from app.persistence.models import Alert, AuditLog, Instrument
from app.realtime import CHANNEL_COMMANDS, key_last_quote

router = APIRouter(prefix="/api", tags=["alerts"], dependencies=[Depends(require_owner)])

MAX_ACTIVE_ALERTS = 200


class AlertIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    direction: Literal["above", "below"]
    price: Decimal = Field(gt=0, max_digits=24, decimal_places=10)
    note: str | None = Field(default=None, max_length=200)


class AlertOut(BaseModel):
    id: int
    symbol: str
    direction: str
    price: Decimal
    note: str | None
    status: str
    created_at: datetime
    triggered_at: datetime | None
    trigger_price: Decimal | None
    trigger_source: str | None
    trigger_feed_class: str | None


def _out(a: Alert) -> AlertOut:
    return AlertOut(id=a.id, symbol=a.instrument.symbol, direction=a.direction, price=a.price,
                    note=a.note, status=a.status, created_at=a.created_at,
                    triggered_at=a.triggered_at, trigger_price=a.trigger_price,
                    trigger_source=a.trigger_source, trigger_feed_class=a.trigger_feed_class)


async def _notify_worker(redis: Redis) -> None:
    await redis.publish(CHANNEL_COMMANDS, json.dumps({"type": "alerts.changed"}))


@router.get("/alerts")
async def list_alerts(status: Literal["active", "triggered", "cancelled"] | None = None,
                      symbol: str | None = Query(default=None, max_length=32),
                      db: AsyncSession = Depends(get_db)) -> list[AlertOut]:
    stmt = select(Alert).join(Alert.instrument)
    if status:
        stmt = stmt.where(Alert.status == status)
    if symbol:
        stmt = stmt.where(Instrument.symbol == symbol)
    rows = (await db.scalars(stmt.order_by(Alert.created_at.desc()).limit(500))).all()
    return [_out(a) for a in rows]


@router.post("/alerts", status_code=201)
async def create_alert(body: AlertIn, db: AsyncSession = Depends(get_db),
                       redis: Redis = Depends(get_redis)) -> AlertOut:
    inst = await db.scalar(select(Instrument).where(Instrument.symbol == body.symbol))
    if inst is None:
        raise HTTPException(422, f"unknown instrument {body.symbol!r}")
    active = len((await db.scalars(select(Alert.id).where(Alert.status == "active"))).all())
    if active >= MAX_ACTIVE_ALERTS:
        raise HTTPException(422, f"at most {MAX_ACTIVE_ALERTS} active alerts")
    a = Alert(instrument_id=inst.id, direction=body.direction, price=body.price, note=body.note,
              status="active")
    db.add(a)
    await db.flush()
    db.add(AuditLog(actor="owner", action="alert.created", detail={
        "alert_id": a.id, "symbol": inst.symbol, "direction": body.direction,
        "price": str(body.price)}))
    await db.commit()
    await db.refresh(a, ["instrument", "created_at"])
    await _notify_worker(redis)
    return _out(a)


@router.delete("/alerts/{alert_id}", status_code=204)
async def cancel_alert(alert_id: int, db: AsyncSession = Depends(get_db),
                       redis: Redis = Depends(get_redis)) -> Response:
    a = await db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "no such alert")
    if a.status == "active":  # triggered alerts stay as a record; cancelling is a no-op
        a.status = "cancelled"
        db.add(AuditLog(actor="owner", action="alert.cancelled", detail={"alert_id": a.id}))
        await db.commit()
        await _notify_worker(redis)
    return Response(status_code=204)


@router.get("/quotes/last")
async def last_quotes(symbols: str = Query(max_length=400),
                      redis: Redis = Depends(get_redis)) -> dict[str, Any]:
    """Most recent real quote the worker saw per symbol (with its own timestamp), or null."""
    syms = [s for s in symbols.split(",") if s][:20]
    vals = await redis.mget([key_last_quote(s) for s in syms]) if syms else []
    return {s: (json.loads(v) if v else None) for s, v in zip(syms, vals, strict=True)}
