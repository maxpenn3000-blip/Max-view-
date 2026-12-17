"""Provider-independent market-data contract.

Every data vendor (free or paid) is an independent adapter that implements this
contract. Nothing outside ``app.marketdata`` knows which vendor produced a value:
consumers see ``Candle``/``Quote`` objects carrying ``Provenance``.

Adding a paid vendor later = one new adapter module + one registry entry.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.domain import AssetClass, CandleSeries, FeedClass, LineSeries, Quote, Timeframe


class Capability(StrEnum):
    CANDLES = "candles"
    QUOTES = "quotes"
    STREAM = "stream"
    BID_ASK = "bid_ask"
    VOLUME = "volume"
    MARKET_STATUS = "market_status"
    NEWS = "news"
    ECONOMIC_CALENDAR = "economic_calendar"
    MACRO_SERIES = "macro_series"


class CostTier(StrEnum):
    FREE = "free"
    PAID = "paid"


class AdapterStatus(StrEnum):
    READY = "ready"  # implemented and usable now
    NEEDS_CREDENTIALS = "needs_credentials"  # implemented, free key not yet configured
    NOT_IMPLEMENTED = "not_implemented"  # declared; implementation scheduled
    DISABLED_PAID = "disabled_paid"  # paid service: off until the owner approves it


class AssetCoverage(BaseModel):
    asset_class: AssetClass
    feed_classes: list[FeedClass]
    delay_seconds: int = 0
    note: str | None = None


class ProviderDescriptor(BaseModel):
    id: str
    name: str
    website: str
    cost_tier: CostTier
    coverage: list[AssetCoverage]
    capabilities: list[Capability]
    credential_settings: list[str] = Field(
        default_factory=list, description="Names of TV_* settings this adapter needs"
    )
    implemented_in: str = Field(description="Milestone that delivers the implementation")
    implemented: bool = False
    terms_note: str = ""

    def asset_classes(self) -> set[AssetClass]:
        return {c.asset_class for c in self.coverage}


class CapabilityNotAvailable(Exception):
    """Raised when an adapter is asked for something it cannot (yet) provide.

    Callers must surface this as *missing data*; they must never substitute values.
    """


class MarketDataProvider:
    """Base class for adapters. Methods raise until the adapter implements them."""

    descriptor: ProviderDescriptor
    #: Timeframes the provider serves directly. Others are aggregated from real bars.
    native_timeframes: frozenset[Timeframe] = frozenset()
    #: Max bars the provider can return for a timeframe, if it limits history (e.g. Kraken).
    history_limit_bars: int | None = None
    #: Line-series providers (one value per period) instead of OHLC candles.
    line_series: bool = False

    async def get_line_series(
        self, provider_symbol: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> LineSeries:
        raise CapabilityNotAvailable(f"{self.descriptor.id}: line series not available")

    async def get_candles(
        self, provider_symbol: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> CandleSeries:
        raise CapabilityNotAvailable(
            f"{self.descriptor.id}: candles not available "
            f"(implementation scheduled for {self.descriptor.implemented_in})"
        )

    async def get_quote(self, provider_symbol: str) -> Quote:
        raise CapabilityNotAvailable(f"{self.descriptor.id}: quotes not available")

    def stream_quotes(self, provider_symbols: list[str]) -> AsyncIterator[Quote]:
        raise CapabilityNotAvailable(f"{self.descriptor.id}: streaming not available")

    async def aclose(self) -> None:  # release HTTP clients / sockets
        return None
