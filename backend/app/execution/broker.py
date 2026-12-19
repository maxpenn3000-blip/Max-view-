"""PaperBroker: applies fills to the simulated account. PAPER ONLY.

It performs no checks of its own: every call comes from ``app.risk.engine`` inside a
transaction that holds the account row lock, after the risk rules have run. Import-linter
guarantees nothing else can import this module.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution import EXECUTION_MODE
from app.execution.fills import CostModel, Fill, fee, opposite, q
from app.persistence.models import PaperAccount, PaperFill, PaperOrder, PaperPosition

assert EXECUTION_MODE == "paper"  # noqa: S101 - a hard invariant, not input validation


def pnl(side: str, qty: Decimal, entry: Decimal, exit_: Decimal, multiplier: Decimal,
        fx: Decimal) -> Decimal:
    sign = 1 if side == "long" else -1
    return q((exit_ - entry) * qty * multiplier * fx * sign)


@dataclass(frozen=True)
class QuoteSnap:
    symbol: str
    bid: Decimal | None
    ask: Decimal | None
    last: Decimal | None
    source: str
    feed_class: str
    delay_seconds: int
    as_of: datetime


def _fill_row(order: PaperOrder, pos: PaperPosition, f: Fill, qty: Decimal, fee_: Decimal,
              fx: Decimal, qs: QuoteSnap, now: datetime,
              realized: Decimal | None) -> PaperFill:
    return PaperFill(order_id=order.id, account_id=order.account_id,
                     instrument_id=order.instrument_id, position_id=pos.id, side=order.side,
                     qty=qty, price=f.price, fee=fee_, fx_rate=fx, realized_pnl=realized, ts=now,
                     basis=f.basis, slippage_bps=f.slippage_bps, quote_bid=qs.bid,
                     quote_ask=qs.ask, quote_last=qs.last, quote_source=qs.source,
                     quote_feed_class=qs.feed_class, quote_as_of=qs.as_of)


def _exit_order(pos: PaperPosition, role: str, price: Decimal) -> PaperOrder:
    side = "sell" if pos.side == "long" else "buy"
    return PaperOrder(id=uuid.uuid4(), account_id=pos.account_id,
                      instrument_id=pos.instrument_id, side=side,
                      type="stop" if role == "stop_loss" else "limit", role=role, qty=pos.qty,
                      stop_price=price if role == "stop_loss" else None,
                      limit_price=price if role == "take_profit" else None,
                      position_id=pos.id, status="working")


async def exit_orders(db: AsyncSession, pos: PaperPosition) -> list[PaperOrder]:
    return list((await db.scalars(select(PaperOrder).where(
        PaperOrder.position_id == pos.id, PaperOrder.status == "working",
        PaperOrder.role.in_(("stop_loss", "take_profit"))))).all())


async def set_exit(db: AsyncSession, pos: PaperPosition, role: str,
                   price: Decimal | None, now: datetime) -> None:
    """Create, move or cancel the position's stop-loss / take-profit order."""
    current = [o for o in await exit_orders(db, pos) if o.role == role]
    for o in current[1:]:
        o.status, o.reason, o.updated_at = "cancelled", "duplicate exit order", now
    if price is None:
        for o in current[:1]:
            o.status, o.reason, o.updated_at = "cancelled", "removed by owner", now
        return
    if current:
        o = current[0]
        if role == "stop_loss":
            o.stop_price = price
        else:
            o.limit_price = price
        o.qty, o.updated_at = pos.qty, now
    else:
        db.add(_exit_order(pos, role, price))


async def open_position(db: AsyncSession, acct: PaperAccount, order: PaperOrder, f: Fill,
                        qs: QuoteSnap, *, multiplier: Decimal, currency: str, fx: Decimal,
                        cost: CostModel, now: datetime) -> PaperPosition:
    fee_ = fee(f.price, order.qty, multiplier, cost) * fx
    side = "long" if order.side == "buy" else "short"
    risk = (q(abs(f.price - order.sl_price) * order.qty * multiplier * fx)
            if order.sl_price is not None else None)
    pos = PaperPosition(id=uuid.uuid4(), account_id=acct.id, instrument_id=order.instrument_id,
                        side=side, qty=order.qty, initial_qty=order.qty, entry_price=f.price,
                        multiplier=multiplier, currency=currency, fx_entry=fx,
                        initial_stop=order.sl_price, initial_risk=risk, realized_pnl=Decimal(0),
                        fees=q(fee_), exit_value=Decimal(0), status="open", opened_at=now,
                        mark_price=f.price, mark_at=now, mark_source=qs.source,
                        detection_id=order.detection_id, note=order.note)
    db.add(pos)
    await db.flush()
    order.status, order.filled_at, order.position_id, order.updated_at = (
        "filled", now, pos.id, now)
    acct.cash = q(acct.cash - fee_)
    db.add(_fill_row(order, pos, f, order.qty, q(fee_), fx, qs, now, None))
    if order.sl_price is not None:
        db.add(_exit_order(pos, "stop_loss", order.sl_price))
    if order.tp_price is not None:
        db.add(_exit_order(pos, "take_profit", order.tp_price))
    return pos


async def reduce_position(db: AsyncSession, acct: PaperAccount, order: PaperOrder,
                          pos: PaperPosition, f: Fill, qty: Decimal, qs: QuoteSnap, *,
                          fx: Decimal, cost: CostModel, now: datetime) -> Decimal:
    """Close ``qty`` of the position at the fill. Returns realized P&L (USD, before fees).
    When the position is flat, its other exit orders are cancelled (one-cancels-other)."""
    qty = min(qty, pos.qty)
    realized = pnl(pos.side, qty, pos.entry_price, f.price, pos.multiplier, fx)
    fee_ = q(fee(f.price, qty, pos.multiplier, cost) * fx)
    pos.qty = pos.qty - qty
    pos.realized_pnl = q(pos.realized_pnl + realized)
    pos.fees = q(pos.fees + fee_)
    pos.exit_value = q(pos.exit_value + f.price * qty)
    pos.mark_price, pos.mark_at, pos.mark_source = f.price, now, qs.source
    acct.cash = q(acct.cash + realized - fee_)
    order.status, order.filled_at, order.position_id, order.updated_at = (
        "filled", now, pos.id, now)
    db.add(_fill_row(order, pos, f, qty, fee_, fx, qs, now, realized))
    others = [o for o in await exit_orders(db, pos) if o.id != order.id]
    if pos.qty <= 0:
        pos.status, pos.closed_at = "closed", now
        for o in others:
            o.status, o.reason, o.updated_at = "cancelled", "position closed (OCO)", now
    else:
        for o in others:
            o.qty, o.updated_at = pos.qty, now
    return realized


def close_order(pos: PaperPosition, qty: Decimal, now: datetime) -> PaperOrder:
    side = opposite("buy" if pos.side == "long" else "sell")
    return PaperOrder(id=uuid.uuid4(), account_id=pos.account_id,
                      instrument_id=pos.instrument_id, side=side, type="market", role="close",
                      qty=qty, position_id=pos.id, status="working", created_at=now,
                      updated_at=now)


def cancel(order: PaperOrder, reason: str, now: datetime) -> None:
    order.status, order.reason, order.updated_at = "cancelled", reason, now
