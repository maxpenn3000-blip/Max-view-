"""Position-size calculator (pure): risk amount / (stop distance x contract value)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.execution.fills import BPS, q
from app.risk.specs import floor_step


@dataclass(frozen=True)
class SizeResult:
    qty: Decimal
    risk_budget: Decimal  # USD the settings allow to lose on this trade
    risk_at_qty: Decimal  # USD actually at risk with the rounded quantity
    per_unit_risk: Decimal  # USD lost per unit if the stop is hit (incl. slippage + fees)
    notional: Decimal
    note: str


def size(*, equity: Decimal, risk_pct: Decimal, entry: Decimal, stop: Decimal,
         multiplier: Decimal, fx: Decimal, step: Decimal, slippage_bps: Decimal = Decimal(0),
         fee_bps: Decimal = Decimal(0)) -> SizeResult:
    if entry <= 0 or stop <= 0 or entry == stop:
        raise ValueError("entry and stop must be positive and different")
    if equity <= 0 or risk_pct <= 0 or fx <= 0 or multiplier <= 0:
        raise ValueError("equity, risk %, fx and multiplier must be positive")
    budget = equity * risk_pct / 100
    per_unit = ((abs(entry - stop) + stop * slippage_bps / BPS) * multiplier * fx
                + entry * multiplier * fx * fee_bps / BPS * 2)
    qty = floor_step(budget / per_unit, step)
    note = ("Quantity rounded down to the instrument's step"
            if qty > 0 else "Risk budget is smaller than one unit at this stop distance")
    return SizeResult(qty, q(budget), q(per_unit * qty), q(per_unit),
                      q(qty * entry * multiplier * fx), note)
