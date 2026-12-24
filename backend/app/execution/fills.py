"""Paper fill rules (pure). Every fill comes from a real quote; nothing here invents a price.

Executable prices ("touch"):
* quote has bid and ask -> buys pay the ask, sells receive the bid (``basis="quoted"``);
* quote has only a last/one-sided price -> a modelled spread is put around it
  (``basis="modelled"``), and every fill records that it was modelled.

Order behaviour (no order book is simulated: an order fills in full or not at all):
* market      buy at ask, sell at bid, plus adverse slippage;
* limit       fills when the touch reaches the limit, at the touch (never worse than the limit);
* stop        triggers when the touch crosses the stop, fills at the touch plus adverse slippage
              (a gap through the stop fills at the gapped price, as it would in a market);
* stop_limit  the stop arms a limit order; it fills only if the limit is still reachable.

Trailing stops (protective stop-losses only): the stop follows the best exit price seen since
it was set (the highest bid for a long's sell stop, the lowest ask for a short's buy stop) at
a fixed distance or percentage, and only ever tightens. It then fills like any stop.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal

Side = Literal["buy", "sell"]
OrderType = Literal["market", "limit", "stop", "stop_limit"]
TrailKind = Literal["amount", "percent"]
PRICE_Q = Decimal("0.0000000001")
BPS = Decimal(10_000)


@dataclass(frozen=True)
class CostModel:
    slippage_bps: Decimal = Decimal(0)  # adverse, on market and stop (taker) fills only
    model_spread_bps: Decimal = Decimal(0)  # full spread, used only when no bid/ask is quoted
    fee_bps: Decimal = Decimal(0)  # on notional, every fill


@dataclass(frozen=True)
class Touch:
    bid: Decimal
    ask: Decimal
    basis: Literal["quoted", "modelled"]


@dataclass(frozen=True)
class Fill:
    price: Decimal
    basis: Literal["quoted", "modelled"]
    slippage_bps: Decimal
    armed: bool = False  # a stop_limit armed on this same quote


@dataclass(frozen=True)
class Arm:
    """A stop_limit's stop was hit but its limit is not reachable yet."""


def q(x: Decimal) -> Decimal:
    return x.quantize(PRICE_Q, rounding=ROUND_HALF_EVEN)


def touch(bid: Decimal | None, ask: Decimal | None, last: Decimal | None,
          model_spread_bps: Decimal) -> Touch | None:
    if bid is not None and ask is not None and bid > 0 and ask >= bid:
        return Touch(bid, ask, "quoted")
    ref = last if last is not None else (bid if bid is not None else ask)
    if ref is None or ref <= 0:
        return None
    half = ref * model_spread_bps / BPS / 2
    return Touch(q(ref - half), q(ref + half), "modelled")


def mid(t: Touch) -> Decimal:
    return q((t.bid + t.ask) / 2)


def _taker(side: Side, t: Touch, slip: Decimal) -> Fill:
    px = t.ask * (1 + slip / BPS) if side == "buy" else t.bid * (1 - slip / BPS)
    return Fill(q(px), t.basis, slip)


def _limit_reachable(side: Side, limit: Decimal, t: Touch) -> bool:
    return t.ask <= limit if side == "buy" else t.bid >= limit


def _stop_hit(side: Side, stop: Decimal, t: Touch) -> bool:
    return t.ask >= stop if side == "buy" else t.bid <= stop


def evaluate(side: Side, otype: OrderType, t: Touch, cost: CostModel, *,
             limit: Decimal | None = None, stop: Decimal | None = None,
             armed: bool = False) -> Fill | Arm | None:
    """What a working order does on this quote: fill, arm (stop_limit) or nothing."""
    if otype == "market":
        return _taker(side, t, cost.slippage_bps)
    if otype == "limit":
        if limit is None:
            raise ValueError("limit order needs a limit price")
        if _limit_reachable(side, limit, t):
            return Fill(t.ask if side == "buy" else t.bid, t.basis, Decimal(0))
        return None
    if otype == "stop":
        if stop is None:
            raise ValueError("stop order needs a stop price")
        return _taker(side, t, cost.slippage_bps) if _stop_hit(side, stop, t) else None
    if otype == "stop_limit":
        if stop is None or limit is None:
            raise ValueError("stop-limit order needs stop and limit prices")
        now_armed = armed or _stop_hit(side, stop, t)
        if not now_armed:
            return None
        if _limit_reachable(side, limit, t):
            return Fill(t.ask if side == "buy" else t.bid, t.basis, Decimal(0),
                        armed=not armed)
        return None if armed else Arm()
    raise ValueError(f"unknown order type {otype}")


def expected_entry(side: Side, otype: OrderType, t: Touch | None, cost: CostModel, *,
                   limit: Decimal | None = None, stop: Decimal | None = None) -> Decimal | None:
    """The worst price an entry is expected to fill at, for risk checks and sizing, so the
    stop-loss/take-profit placement and risk are measured from where the fill really lands:
    market at the touch plus slippage; stop at the stop (or the touch, if already through it)
    plus slippage; limit and stop-limit at the limit (a fill is never worse than it)."""
    if otype in ("limit", "stop_limit"):
        return limit
    if otype == "market":
        return None if t is None else _taker(side, t, cost.slippage_bps).price
    if stop is None:
        return None
    ref = stop if t is None else (max(stop, t.ask) if side == "buy" else min(stop, t.bid))
    slip = cost.slippage_bps / BPS
    return q(ref * (1 + slip) if side == "buy" else ref * (1 - slip))


def trail_level(exit_side: Side, ref: Decimal, kind: TrailKind, value: Decimal) -> Decimal:
    """The stop ``value`` (a price distance, or a percentage) away from ``ref`` on the
    protective side: below it for a sell stop (long), above it for a buy stop (short)."""
    if value <= 0:
        raise ValueError("trail distance must be positive")
    if kind == "percent":
        f = value / 100
        return q(ref * (1 - f) if exit_side == "sell" else ref * (1 + f))
    return q(ref - value if exit_side == "sell" else ref + value)


def trail(exit_side: Side, t: Touch, kind: TrailKind, value: Decimal, ref: Decimal,
          stop: Decimal) -> tuple[Decimal, Decimal] | None:
    """Ratchet a trailing stop on a quote. Returns the new (reference, stop), or None when
    the quote sets no new best price. The stop never loosens, and since the distance is
    positive it always stays on the protective side of the price that moved it."""
    px = t.bid if exit_side == "sell" else t.ask
    better = px > ref if exit_side == "sell" else px < ref
    if not better:
        return None
    level = trail_level(exit_side, px, kind, value)
    new_stop = max(stop, level) if exit_side == "sell" else min(stop, level)
    return px, new_stop


def fee(price: Decimal, qty: Decimal, multiplier: Decimal, cost: CostModel) -> Decimal:
    return q(price * qty * multiplier * cost.fee_bps / BPS)


def opposite(side: Side) -> Side:
    return "sell" if side == "buy" else "buy"
