"""Contract specifications used to value positions (pure).

Multipliers are the exchanges' published contract sizes (e.g. CME E-mini S&P 500 = $50 x
index). They are facts about the contract, not prices. Futures currently have no price feed in
TraderView (that needs a paid source), so futures orders are rejected for lack of a quote; the
specs are here so valuation is right once a feed is approved.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

FUTURE_MULTIPLIERS: dict[str, Decimal] = {
    "ES1!": Decimal(50), "NQ1!": Decimal(20), "YM1!": Decimal(5), "RTY1!": Decimal(50),
    "CL1!": Decimal(1000), "NG1!": Decimal(10_000), "GC1!": Decimal(100),
    "SI1!": Decimal(5000), "HG1!": Decimal(25_000), "ZN1!": Decimal(1000),
    "6E1!": Decimal(125_000),
}

QTY_STEP: dict[str, Decimal] = {
    "crypto": Decimal("0.00000001"),
    "forex": Decimal(1),  # units of the base currency
    "stock": Decimal(1),
    "etf": Decimal(1),
    "future": Decimal(1),
    "commodity": Decimal(1),
    "index": Decimal(1),
}


@dataclass(frozen=True)
class Spec:
    symbol: str
    asset_class: str
    currency: str  # currency the price (and so P&L) is quoted in
    multiplier: Decimal
    qty_step: Decimal
    tradable: bool
    reason: str | None = None


def spec(symbol: str, asset_class: str, currency: str) -> Spec:
    mult = FUTURE_MULTIPLIERS.get(symbol, Decimal(1)) if asset_class == "future" else Decimal(1)
    step = QTY_STEP.get(asset_class, Decimal(1))
    if currency == "%":
        return Spec(symbol, asset_class, currency, mult, step, False,
                    "a yield is not a tradable price")
    if asset_class == "future" and symbol not in FUTURE_MULTIPLIERS:
        return Spec(symbol, asset_class, currency, mult, step, False,
                    "no contract specification on file")
    return Spec(symbol, asset_class, currency, mult, step, True)


def on_step(qty: Decimal, step: Decimal) -> bool:
    return qty > 0 and (qty / step) == (qty / step).to_integral_value()


def floor_step(qty: Decimal, step: Decimal) -> Decimal:
    if qty <= 0:
        return Decimal(0)
    return ((qty / step).to_integral_value(rounding="ROUND_FLOOR") * step).normalize()
