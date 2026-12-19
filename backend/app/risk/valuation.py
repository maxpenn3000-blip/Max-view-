"""Valuation helpers (pure): currency conversion and P&L in the account currency (USD)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from app.execution.fills import q

ACCOUNT_CCY = "USD"


def fx_to_usd(currency: str, mids: Mapping[str, Decimal]) -> Decimal | None:
    """Rate converting one unit of ``currency`` to USD from live mid prices, or None.

    None means the conversion cannot be done from real data, and callers must not guess.
    """
    if currency == ACCOUNT_CCY:
        return Decimal(1)
    direct = mids.get(f"{currency}/USD")
    if direct is not None and direct > 0:
        return direct
    inverse = mids.get(f"USD/{currency}")
    if inverse is not None and inverse > 0:
        return q(Decimal(1) / inverse)
    return None


def fx_pair_for(currency: str) -> tuple[str, str]:
    """The instruments whose quotes can convert ``currency`` (direct first)."""
    return f"{currency}/USD", f"USD/{currency}"


def direction(side: str) -> int:
    return 1 if side in ("long", "buy") else -1


def pnl(side: str, qty: Decimal, entry: Decimal, exit_: Decimal, multiplier: Decimal,
        fx: Decimal) -> Decimal:
    return q((exit_ - entry) * qty * multiplier * fx * direction(side))


def notional(qty: Decimal, price: Decimal, multiplier: Decimal, fx: Decimal) -> Decimal:
    return q(abs(qty * price * multiplier * fx))
