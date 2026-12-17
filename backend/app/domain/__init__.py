"""Core domain types shared by every module. Depends on nothing else in the app."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AssetClass(StrEnum):
    FOREX = "forex"
    STOCK = "stock"
    ETF = "etf"
    FUTURE = "future"
    COMMODITY = "commodity"
    INDEX = "index"
    CRYPTO = "crypto"


ASSET_CLASS_LABELS: dict[AssetClass, str] = {
    AssetClass.FOREX: "Forex",
    AssetClass.STOCK: "Stocks",
    AssetClass.ETF: "ETFs",
    AssetClass.FUTURE: "Futures",
    AssetClass.COMMODITY: "Commodities",
    AssetClass.INDEX: "Indices",
    AssetClass.CRYPTO: "Crypto",
}


class Timeframe(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1D"
    W1 = "1W"

    @property
    def duration(self) -> timedelta:
        return _TF_DURATION[self]


_TF_DURATION = {
    Timeframe.M1: timedelta(minutes=1),
    Timeframe.M5: timedelta(minutes=5),
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.M30: timedelta(minutes=30),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.D1: timedelta(days=1),
    Timeframe.W1: timedelta(weeks=1),
}

PREFERRED_ANALYSIS_TIMEFRAMES = (Timeframe.M15, Timeframe.M30, Timeframe.H4)


class FeedClass(StrEnum):
    """How fresh/real a piece of market data is. Shown on every price in the UI."""

    REALTIME = "realtime"  # streamed as it happens from the venue/provider
    DELAYED = "delayed"  # real data, intentionally delayed (delay_seconds > 0)
    HISTORICAL = "historical"  # completed bars / end-of-day, not a live price
    SIMULATED = "simulated"  # generated (tests, replay demos). Never a real price.


class Provenance(BaseModel):
    """Attached to every quote and candle. Data without provenance is rejected."""

    model_config = ConfigDict(frozen=True)

    source: str = Field(min_length=1, description="Provider id, e.g. 'oanda'")
    feed_class: FeedClass
    delay_seconds: int = Field(ge=0, default=0)
    as_of: datetime = Field(description="When the provider produced this value (UTC)")
    note: str | None = Field(default=None, description="e.g. 'IEX venue only'")

    @model_validator(mode="after")
    def _consistent(self) -> Provenance:
        if self.as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware (UTC)")
        if self.feed_class is FeedClass.DELAYED and self.delay_seconds <= 0:
            raise ValueError("delayed data must state delay_seconds > 0")
        if self.feed_class is FeedClass.REALTIME and self.delay_seconds != 0:
            raise ValueError("realtime data cannot carry a delay; classify it as delayed")
        return self


class Candle(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts: datetime  # bar open time, UTC
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None = None  # None = provider does not report volume (e.g. spot FX)
    complete: bool = True

    @model_validator(mode="after")
    def _ohlc_sane(self) -> Candle:
        if self.ts.tzinfo is None:
            raise ValueError("ts must be timezone-aware (UTC)")
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise ValueError("high/low must bound open and close")
        if self.volume is not None and self.volume < 0:
            raise ValueError("volume cannot be negative")
        return self


class CandleSeries(BaseModel):
    symbol: str
    timeframe: Timeframe
    provenance: Provenance
    candles: list[Candle]
    gaps: list[tuple[datetime, datetime]] = Field(
        default_factory=list,
        description="Missing ranges. Gaps are reported, never filled with invented bars.",
    )


class Quote(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    bid: Decimal | None = None
    ask: Decimal | None = None
    last: Decimal | None = None
    provenance: Provenance

    @model_validator(mode="after")
    def _has_price(self) -> Quote:
        if self.bid is None and self.ask is None and self.last is None:
            raise ValueError("a quote needs at least one of bid, ask or last")
        if self.bid is not None and self.ask is not None and self.bid > self.ask:
            raise ValueError("bid cannot exceed ask")
        return self


class LinePoint(BaseModel):
    model_config = ConfigDict(frozen=True)
    ts: datetime
    value: Decimal


class LineSeries(BaseModel):
    """Single-value observations (e.g. a FRED daily index close or a yield).

    Kept separate from candles on purpose: drawing one value as a candle would
    invent an intraday high/low range that the source never reported.
    """

    symbol: str
    timeframe: Timeframe
    provenance: Provenance
    points: list[LinePoint]
