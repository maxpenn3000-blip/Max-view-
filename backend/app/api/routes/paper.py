"""Paper trading and risk API. PAPER ONLY: every mutation goes through app.risk.engine."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_owner
from app.journal import avg_exit, closed_trade, net_pnl, r_multiple
from app.journal.stats import compute
from app.persistence.models import (
    EquitySnapshot,
    PaperAccount,
    PaperFill,
    PaperOrder,
    PaperPosition,
    RiskEvent,
)
from app.risk import execution_mode
from app.risk.engine import Conflict, NotFound, OrderRequest, Result, RiskEngine, Trail
from app.risk.rules import RiskSettings, checks_json

router = APIRouter(prefix="/api", tags=["paper"], dependencies=[Depends(require_owner)])

Price = Field(default=None, gt=0, max_digits=24, decimal_places=10)


def engine(request: Request) -> RiskEngine:
    return request.app.state.risk


def s(v: Any) -> str | None:
    return None if v is None else str(v)


async def _call(coro: Any) -> Any:
    try:
        return await coro
    except NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


class TrailIn(BaseModel):
    """A trailing stop-loss: ``value`` is a price distance (``amount``) or a percentage."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["amount", "percent"]
    value: Decimal = Field(gt=0, max_digits=24, decimal_places=10)

    @model_validator(mode="after")
    def _range(self) -> TrailIn:
        if self.kind == "percent" and self.value >= 50:
            raise ValueError("a trailing percentage must be below 50")
        return self

    def spec(self) -> Trail:
        return Trail(self.kind, self.value)


class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["buy", "sell"]
    type: Literal["market", "limit", "stop", "stop_limit"]
    qty: Decimal = Field(gt=0, max_digits=30, decimal_places=10)
    limit_price: Decimal | None = Price
    stop_price: Decimal | None = Price
    stop_loss: Decimal | None = Price
    take_profit: Decimal | None = Price
    trailing_stop: TrailIn | None = None  # instead of a fixed stop_loss
    client_order_id: str | None = Field(default=None, min_length=8, max_length=64,
                                        pattern=r"^[A-Za-z0-9_-]+$")
    detection_id: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _prices(self) -> OrderIn:
        need_limit = self.type in ("limit", "stop_limit")
        need_stop = self.type in ("stop", "stop_limit")
        if need_limit != (self.limit_price is not None):
            raise ValueError("limit_price is required for limit and stop-limit orders only")
        if need_stop != (self.stop_price is not None):
            raise ValueError("stop_price is required for stop and stop-limit orders only")
        if self.trailing_stop is not None and self.stop_loss is not None:
            raise ValueError("give either stop_loss or trailing_stop, not both")
        return self


def order_out(o: PaperOrder) -> dict[str, Any]:
    return {"id": str(o.id), "symbol": o.instrument.symbol, "side": o.side, "type": o.type,
            "role": o.role, "qty": s(o.qty), "limit_price": s(o.limit_price),
            "stop_price": s(o.stop_price), "armed": o.armed, "stop_loss": s(o.sl_price),
            "take_profit": s(o.tp_price), "position_id": s(o.position_id), "status": o.status,
            "trailing": trail_out(o),
            "reason": o.reason, "detection_id": o.detection_id, "note": o.note,
            "created_at": o.created_at, "updated_at": o.updated_at, "filled_at": o.filled_at,
            "client_order_id": o.client_order_id}


def trail_out(o: PaperOrder | None) -> dict[str, Any] | None:
    if o is None or not o.trail_kind:
        return None
    return {"kind": o.trail_kind, "value": s(o.trail_value), "best_price": s(o.trail_ref)}


def position_out(p: PaperPosition, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": str(p.id), "symbol": p.instrument.symbol,
            "asset_class": p.instrument.asset_class, "side": p.side, "qty": s(p.qty),
            "initial_qty": s(p.initial_qty), "entry_price": s(p.entry_price),
            "avg_exit": s(avg_exit(p)), "multiplier": s(p.multiplier), "currency": p.currency,
            "initial_stop": s(p.initial_stop), "initial_risk": s(p.initial_risk),
            "realized_pnl": s(p.realized_pnl), "fees": s(p.fees), "net_pnl": s(net_pnl(p)),
            "r_multiple": s(r_multiple(p)), "status": p.status, "opened_at": p.opened_at,
            "closed_at": p.closed_at, "detection_id": p.detection_id, "note": p.note,
            **(extra or {})}


def result_out(r: Result) -> dict[str, Any]:
    return {"ok": r.ok, "message": r.message, "checks": checks_json(r.checks),
            "duplicate": r.duplicate, "order": order_out(r.order) if r.order else None,
            "position": position_out(r.position) if r.position else None}


def settings_out(st: RiskSettings, pending: dict | None, pending_from: datetime | None
                 ) -> dict[str, Any]:
    return {"values": st.model_dump(mode="json"), "pending": pending,
            "pending_from": pending_from, "defaults": RiskSettings().model_dump(mode="json")}


async def _account(db: AsyncSession) -> PaperAccount:
    acct = await db.scalar(select(PaperAccount).where(PaperAccount.status == "active"))
    if acct is None:
        raise HTTPException(409, "no active paper account")
    return acct


# ---------------------------------------------------------------- account
@router.get("/paper/account")
async def account(eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    o = await eng.overview()
    acct, val = o["account"], o["valuation"]
    positions = []
    for v in val.positions:
        p = v.position
        exits = o["exits"].get(p.id, [])
        sl = next((x for x in exits if x.role == "stop_loss"), None)
        tp = next((x for x in exits if x.role == "take_profit"), None)
        open_r = (v.unrealized / p.initial_risk if p.initial_risk else None)
        positions.append(position_out(p, {
            "mark": s(v.mark), "mark_at": v.mark_at, "mark_source": v.mark_source,
            "mark_stale": v.stale, "fx": s(v.fx), "fx_basis": v.fx_basis,
            "unrealized": s(v.unrealized), "notional": s(v.notional),
            "open_r": s(open_r.quantize(Decimal("0.01")) if open_r is not None else None),
            "stop_loss": s(sl.stop_price) if sl else None,
            "stop_loss_order": str(sl.id) if sl else None,
            "trailing_stop": trail_out(sl),
            "take_profit": s(tp.limit_price) if tp else None,
            "take_profit_order": str(tp.id) if tp else None}))
    lo = o["lockout"]
    sess = o["session"]
    return {
        "execution": execution_mode(),
        "account": {"id": acct.id, "currency": acct.currency,
                    "starting_balance": s(acct.starting_balance), "cash": s(val.cash),
                    "unrealized": s(val.unrealized), "equity": s(val.equity),
                    "created_at": acct.created_at},
        "valuation_note": val.note, "stale_marks": val.stale,
        "exposure": {k: s(v) for k, v in val.exposure.items()},
        "open_count": val.open_count,
        "session": {k: (s(v) if isinstance(v, Decimal) else v) for k, v in sess.items()},
        "lockout": None if lo is None else {"reason": lo.reason, "message": lo.message,
                                            "created_at": lo.created_at, "until": lo.until},
        "settings": settings_out(o["settings"], o["pending"], o["pending_from"]),
        "positions": positions,
    }


class ResetIn(BaseModel):
    starting_balance: Decimal = Field(ge=100, le=100_000_000, max_digits=24, decimal_places=2)


@router.post("/paper/reset")
async def reset(body: ResetIn, eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    acct = await _call(eng.reset(body.starting_balance))
    return {"id": acct.id, "starting_balance": s(acct.starting_balance)}


# ---------------------------------------------------------------- orders
@router.post("/paper/orders")
async def submit(body: OrderIn, eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    data = body.model_dump(exclude={"trailing_stop"})
    req = OrderRequest(**data, trail=body.trailing_stop.spec() if body.trailing_stop else None)
    return result_out(await _call(eng.submit(req)))


@router.get("/paper/orders")
async def list_orders(status: Literal["working", "filled", "cancelled", "rejected"] | None = None,
                      limit: int = Query(100, ge=1, le=500),
                      db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    acct = await _account(db)
    stmt = select(PaperOrder).where(PaperOrder.account_id == acct.id)
    if status:
        stmt = stmt.where(PaperOrder.status == status)
    rows = (await db.scalars(stmt.order_by(PaperOrder.created_at.desc()).limit(limit))).all()
    return [order_out(o) for o in rows]


@router.delete("/paper/orders/{order_id}")
async def cancel(order_id: uuid.UUID, eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    return result_out(await _call(eng.cancel_order(order_id)))


# ---------------------------------------------------------------- positions
class CloseIn(BaseModel):
    qty: Decimal | None = Field(default=None, gt=0, max_digits=30, decimal_places=10)


class ModifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stop_loss: Decimal | None = Price
    take_profit: Decimal | None = Price
    trailing_stop: TrailIn | None = None  # instead of a fixed stop_loss

    @model_validator(mode="after")
    def _one_stop(self) -> ModifyIn:
        if self.trailing_stop is not None and self.stop_loss is not None:
            raise ValueError("give either stop_loss or trailing_stop, not both")
        return self


@router.post("/paper/positions/{position_id}/close")
async def close(position_id: uuid.UUID, body: CloseIn,
                eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    return result_out(await _call(eng.close(position_id, body.qty)))


@router.patch("/paper/positions/{position_id}")
async def modify(position_id: uuid.UUID, body: ModifyIn,
                 eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    trail = body.trailing_stop.spec() if body.trailing_stop else None
    return result_out(await _call(eng.modify(position_id, body.stop_loss, body.take_profit,
                                             trail)))


@router.get("/paper/positions")
async def list_positions(status: Literal["open", "closed"] | None = None,
                         limit: int = Query(200, ge=1, le=1000),
                         db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    acct = await _account(db)
    stmt = select(PaperPosition).where(PaperPosition.account_id == acct.id)
    if status:
        stmt = stmt.where(PaperPosition.status == status)
    rows = (await db.scalars(stmt.order_by(PaperPosition.opened_at.desc()).limit(limit))).all()
    return [position_out(p) for p in rows]


@router.get("/paper/fills")
async def list_fills(limit: int = Query(100, ge=1, le=500),
                     db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    acct = await _account(db)
    rows = (await db.scalars(select(PaperFill).where(PaperFill.account_id == acct.id)
                             .order_by(PaperFill.ts.desc(), PaperFill.id.desc())
                             .limit(limit))).all()
    return [{"id": f.id, "order_id": str(f.order_id), "position_id": str(f.position_id),
             "symbol": f.instrument.symbol, "side": f.side, "qty": s(f.qty),
             "price": s(f.price), "fee": s(f.fee), "fx_rate": s(f.fx_rate),
             "realized_pnl": s(f.realized_pnl), "ts": f.ts, "basis": f.basis,
             "slippage_bps": s(f.slippage_bps), "quote": {
                 "bid": s(f.quote_bid), "ask": s(f.quote_ask), "last": s(f.quote_last),
                 "source": f.quote_source, "feed_class": f.quote_feed_class,
                 "as_of": f.quote_as_of}} for f in rows]


@router.get("/paper/equity")
async def equity(limit: int = Query(2000, ge=10, le=10_000),
                 db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    acct = await _account(db)
    rows = (await db.scalars(select(EquitySnapshot).where(EquitySnapshot.account_id == acct.id)
                             .order_by(EquitySnapshot.ts.desc()).limit(limit))).all()
    pts = [{"ts": r.ts, "equity": s(r.equity), "cash": s(r.cash),
            "unrealized": s(r.unrealized), "stale_marks": r.stale_marks} for r in reversed(rows)]
    return {"points": pts, "starting_balance": s(acct.starting_balance)}


@router.get("/paper/stats")
async def stats(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    acct = await _account(db)
    closed = (await db.scalars(select(PaperPosition).where(
        PaperPosition.account_id == acct.id, PaperPosition.status == "closed"))).all()
    eq = (await db.scalars(select(EquitySnapshot.equity).where(
        EquitySnapshot.account_id == acct.id).order_by(EquitySnapshot.ts))).all()
    st = compute([closed_trade(p) for p in closed], list(eq))
    return {k: (s(v) if isinstance(v, Decimal) else v) for k, v in st.__dict__.items()}


class SizeIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["buy", "sell"]
    stop: Decimal | None = Price  # or trailing_stop
    trailing_stop: TrailIn | None = None
    entry: Decimal | None = Price  # explicit planned entry; else derived from the order below
    type: Literal["market", "limit", "stop", "stop_limit"] = "market"
    limit_price: Decimal | None = Price
    stop_price: Decimal | None = Price
    risk_pct: Decimal | None = Field(default=None, gt=0, le=10)


@router.post("/paper/size")
async def position_size(body: SizeIn, eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    r, ctx = await _call(eng.size(body.symbol, body.side, body.stop, body.entry,
                                  body.risk_pct, otype=body.type, limit=body.limit_price,
                                  stop_price=body.stop_price,
                                  trail=body.trailing_stop.spec() if body.trailing_stop else None))
    return {"qty": s(r.qty), "risk_budget": s(r.risk_budget), "risk_at_qty": s(r.risk_at_qty),
            "per_unit_risk": s(r.per_unit_risk), "notional": s(r.notional), "note": r.note,
            **{k: s(v) for k, v in ctx.items()}}


# ---------------------------------------------------------------- risk
@router.get("/risk/settings")
async def get_risk_settings(eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    o = await eng.overview()
    return settings_out(o["settings"], o["pending"], o["pending_from"])


@router.put("/risk/settings")
async def put_risk_settings(body: RiskSettings,
                            eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    """Fields left out keep their current value (not the default)."""
    current = (await eng.overview())["settings"]
    merged = RiskSettings.model_validate({**current.model_dump(),
                                          **body.model_dump(exclude_unset=True)})
    return await _call(eng.update_settings(merged))


class LockIn(BaseModel):
    note: str | None = Field(default=None, max_length=200)


@router.post("/risk/lockout")
async def lockout(body: LockIn, eng: RiskEngine = Depends(engine)) -> dict[str, Any]:
    lo = await _call(eng.lock_self(body.note))
    return {"reason": lo.reason, "message": lo.message, "until": lo.until}


@router.get("/risk/events")
async def events(limit: int = Query(100, ge=1, le=500), before: int | None = None,
                 kind: str | None = Query(default=None, max_length=40),
                 db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    acct = await _account(db)
    stmt = select(RiskEvent).where(RiskEvent.account_id == acct.id)
    if before is not None:
        stmt = stmt.where(RiskEvent.id < before)
    if kind:
        stmt = stmt.where(RiskEvent.kind == kind)
    rows = (await db.scalars(stmt.order_by(RiskEvent.id.desc()).limit(limit))).all()
    return [{"id": e.id, "ts": e.ts, "kind": e.kind, "accepted": e.accepted, "symbol": e.symbol,
             "order_id": s(e.order_id), "message": e.message, "checks": e.checks,
             "detail": e.detail} for e in rows]
