"""OANDA v20 (practice account) — spot FX candles and bid/ask pricing.

Built to the published v20 REST reference; not yet verified against a live account.
Bars are requested with UTC alignment (dailyAlignment=0, alignmentTimezone=UTC,
weeklyAlignment=Monday) so that they line up with every other market in the app.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.domain import Candle, CandleSeries, FeedClass, Provenance, Quote, Timeframe
from app.marketdata.adapters._util import dec, iso, parse_rfc3339
from app.marketdata.adapters.descriptors import OANDA
from app.marketdata.base import MarketDataProvider
from app.marketdata.http import ProviderError, ProviderHTTP
from app.marketdata.resilience import TokenBucket

GRANULARITY = {Timeframe.M1: "M1", Timeframe.M5: "M5", Timeframe.M15: "M15",
               Timeframe.M30: "M30", Timeframe.H1: "H1", Timeframe.H4: "H4",
               Timeframe.D1: "D", Timeframe.W1: "W"}
MAX_COUNT = 5000
HOSTS = {"practice": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}


class OandaProvider(MarketDataProvider):
    descriptor = OANDA
    native_timeframes = frozenset(GRANULARITY)

    def __init__(self, token: str, account_id: str, environment: str = "practice", *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        if environment not in HOSTS:
            raise ValueError("oanda environment must be 'practice' or 'live'")
        # Data access only. This adapter has no order methods; execution is paper-only.
        self.account_id = account_id
        self.http = ProviderHTTP("oanda", HOSTS[environment], transport=transport,
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept-Datetime-Format": "RFC3339"},
                                 limiter=TokenBucket(rate=20, capacity=20))

    def parse_candles(self, payload: dict) -> list[Candle]:
        out = []
        for c in payload.get("candles", []):
            mid = c.get("mid")
            if not mid:
                raise ProviderError("oanda", "candle without mid prices")
            out.append(Candle(ts=parse_rfc3339("oanda", c["time"]), open=dec("oanda", mid["o"]),
                              high=dec("oanda", mid["h"]), low=dec("oanda", mid["l"]),
                              close=dec("oanda", mid["c"]), volume=dec("oanda", c["volume"]),
                              complete=bool(c.get("complete"))))
        return out

    async def get_candles(self, provider_symbol: str, timeframe: Timeframe, start: datetime,
                          end: datetime) -> CandleSeries:
        now = datetime.now(UTC)
        bars: dict[datetime, Candle] = {}
        cursor = start
        step = timeframe.duration * MAX_COUNT
        while cursor < end:
            chunk_end = min(end, cursor + step, now)
            if chunk_end <= cursor:
                break
            payload = await self.http.get_json(f"/v3/instruments/{provider_symbol}/candles", {
                "granularity": GRANULARITY[timeframe], "price": "M", "from": iso(cursor),
                "to": iso(chunk_end), "dailyAlignment": 0, "alignmentTimezone": "UTC",
                "weeklyAlignment": "Monday"})
            for c in self.parse_candles(payload):
                bars[c.ts] = c
            cursor = chunk_end
        return CandleSeries(symbol=provider_symbol, timeframe=timeframe,
                            candles=sorted(bars.values(), key=lambda c: c.ts),
                            provenance=Provenance(
                                source="oanda", feed_class=FeedClass.REALTIME, as_of=now,
                                note="OANDA mid prices; volume is tick count, not traded volume"))

    def parse_pricing(self, provider_symbol: str, payload: dict) -> Quote:
        prices = payload.get("prices") or []
        if not prices:
            raise ProviderError("oanda", "no price returned")
        p = prices[0]
        bids, asks = p.get("bids") or [], p.get("asks") or []
        return Quote(symbol=provider_symbol,
                     bid=dec("oanda", bids[0]["price"]) if bids else None,
                     ask=dec("oanda", asks[0]["price"]) if asks else None,
                     provenance=Provenance(source="oanda", feed_class=FeedClass.REALTIME,
                                           as_of=parse_rfc3339("oanda", p["time"]),
                                           note=None if p.get("tradeable", True)
                                           else "market closed: last available price"))

    async def get_quote(self, provider_symbol: str) -> Quote:
        payload = await self.http.get_json(f"/v3/accounts/{self.account_id}/pricing",
                                           {"instruments": provider_symbol})
        return self.parse_pricing(provider_symbol, payload)

    async def aclose(self) -> None:
        await self.http.aclose()
