"""FRED (St. Louis Fed) observations: daily index closes, yields, dollar index.

One value per period, so it is served as a line series, never as candles.
Built to the published API reference; not yet verified with a live key.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.domain import FeedClass, LinePoint, LineSeries, Provenance, Timeframe
from app.marketdata.adapters._util import dec
from app.marketdata.adapters.descriptors import FRED
from app.marketdata.base import MarketDataProvider
from app.marketdata.http import ProviderError, ProviderHTTP
from app.marketdata.resilience import TokenBucket

FREQUENCY = {Timeframe.D1: None, Timeframe.W1: "w"}  # None = the series' native (daily)


class FredProvider(MarketDataProvider):
    descriptor = FRED
    native_timeframes = frozenset(FREQUENCY)
    line_series = True

    def __init__(self, api_key: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._key = api_key
        self.http = ProviderHTTP("fred", "https://api.stlouisfed.org", transport=transport,
                                 limiter=TokenBucket.per_minute(100))

    def parse_observations(self, payload: dict) -> list[LinePoint]:
        if not isinstance(payload, dict) or "observations" not in payload:
            raise ProviderError("fred", "unexpected observations payload")
        pts = []
        for o in payload["observations"]:
            if o.get("value") in (None, ".", ""):  # FRED marks missing values with "."
                continue  # a gap: left empty, never filled
            ts = datetime.strptime(o["date"], "%Y-%m-%d").replace(tzinfo=UTC)
            pts.append(LinePoint(ts=ts, value=dec("fred", o["value"])))
        return pts

    async def get_line_series(self, provider_symbol: str, timeframe: Timeframe, start: datetime,
                              end: datetime) -> LineSeries:
        if timeframe not in FREQUENCY:
            raise ProviderError("fred", "FRED series are daily; use 1D or 1W")
        params: dict[str, object] = {
            "series_id": provider_symbol, "api_key": self._key, "file_type": "json",
            "observation_start": start.date().isoformat(),
            "observation_end": end.date().isoformat()}
        if FREQUENCY[timeframe]:
            params |= {"frequency": FREQUENCY[timeframe], "aggregation_method": "eop"}
        pts = self.parse_observations(await self.http.get_json("/fred/series/observations",
                                                               params))
        return LineSeries(symbol=provider_symbol, timeframe=timeframe, points=pts,
                          provenance=Provenance(
                              source="fred", feed_class=FeedClass.HISTORICAL,
                              as_of=datetime.now(UTC),
                              note="Daily closing values published with a lag; not a live price"))

    async def aclose(self) -> None:
        await self.http.aclose()
