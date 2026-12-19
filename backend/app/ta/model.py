"""Detection record shared by every TA module (see ARCHITECTURE §5.2).

A detection describes a *pattern that occurred in past, closed bars*. It is never a
trading signal: it carries what was seen, when, at which prices, what would invalidate
it, and the parameters used, so anyone can re-derive it from the stored candles.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

DISCLAIMER = "Pattern detection, not a trading signal."
ENGINE_VERSION = "ta-1.0.0"


class Direction(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"  # e.g. equal highs: a liquidity pool, not a direction


class Status(StrEnum):
    UNCONFIRMED = "unconfirmed"  # formed but its confirmation condition has not happened yet
    CONFIRMED = "confirmed"
    MITIGATED = "mitigated"  # price returned to / used the zone or level
    INVALIDATED = "invalidated"  # the stated invalidation condition happened


class Kind(StrEnum):
    SWING_HIGH = "swing_high"
    SWING_LOW = "swing_low"
    BOS = "break_of_structure"
    CHOCH = "change_of_character"
    FVG = "fair_value_gap"
    ORDER_BLOCK = "order_block"
    LIQUIDITY_SWEEP = "liquidity_sweep"
    EQUAL_HIGHS = "equal_highs"
    EQUAL_LOWS = "equal_lows"
    SUPPORT_RESISTANCE = "support_resistance"
    FIBONACCI = "fibonacci_retracement"
    OPENING_RANGE_BREAKOUT = "opening_range_breakout"
    VOLUME_SPIKE = "volume_spike"


class StatusEvent(BaseModel):
    status: Status
    at: datetime  # close time of the bar that caused the change
    price: Decimal | None = None
    note: str


class Detection(BaseModel):
    id: str
    kind: Kind
    symbol: str
    timeframe: str
    direction: Direction
    formed_at: datetime  # open time of the first bar of the pattern
    detected_at: datetime  # close time of the bar that completed it (no look-ahead)
    bar_range: tuple[datetime, datetime]  # open times of first and last bar involved
    levels: dict[str, Decimal]
    status: Status
    initial_status: Status | None = None  # status when first reported (set on first change)
    history: list[StatusEvent] = Field(default_factory=list)
    invalidation: str
    invalidation_level: Decimal | None = None
    explanation: str
    params: dict[str, Any]
    disclaimer: str = DISCLAIMER

    def set_status(self, status: Status, at: datetime, price: Decimal | None, note: str) -> None:
        if self.initial_status is None:
            self.initial_status = self.status
        self.status = status
        self.history.append(StatusEvent(status=status, at=at, price=price, note=note))


def make_id(kind: Kind, symbol: str, timeframe: str, formed_at: datetime, direction: Direction,
            extra: str = "") -> str:
    stamp = formed_at.strftime('%Y-%m-%dT%H:%MZ')
    base = f"{kind.value}:{symbol}:{timeframe}:{stamp}:{direction.value}"
    return f"{base}:{extra}" if extra else base
