"""Bar access helpers used by every TA module (pure)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.domain import Candle, Timeframe


@dataclass(frozen=True)
class Bars:
    """Closed bars, oldest first, with float views for arithmetic."""

    ts: list[datetime]
    open: list[Decimal]
    high: list[Decimal]
    low: list[Decimal]
    close: list[Decimal]
    volume: list[Decimal | None]
    tf: Timeframe

    @classmethod
    def from_candles(cls, candles: list[Candle], tf: Timeframe) -> Bars:
        cs = sorted((c for c in candles if c.complete), key=lambda c: c.ts)
        return cls([c.ts for c in cs], [c.open for c in cs], [c.high for c in cs],
                   [c.low for c in cs], [c.close for c in cs], [c.volume for c in cs], tf)

    def __len__(self) -> int:
        return len(self.ts)

    def close_time(self, i: int) -> datetime:
        return self.ts[i] + self.tf.duration

    @property
    def step(self) -> timedelta:
        return self.tf.duration

    def f(self, field: str) -> list[float]:
        return [float(v) for v in getattr(self, field)]

    def fmt(self, v: Decimal) -> str:
        return format(v.normalize(), "f")
