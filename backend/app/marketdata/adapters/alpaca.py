"""Alpaca Market Data v2 (free Basic plan): US stocks and ETFs from the IEX venue.

Built to the published Market Data API reference; not yet verified with live keys.
IEX is one exchange (~2-3% of volume): prices are real trades, volume understates
the whole market. Every series says so in its provenance note.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.domain import Candle, CandleSeries, FeedClass, Provenance, Quote, Timeframe
from app.marketdata.adapters._util import dec, iso, parse_rfc3339
from app.marketdata.adapters.descriptors import ALPACA
from app.marketdata.base import MarketDataProvider
from app.marketdata.http import ProviderError, ProviderHTTP
from app.marketdata.resilience import TokenBucket

TIMEFRAME = {Timeframe.M1: "1Min", Timeframe.M5: "5Min", Timeframe.M15: "15Min",
             Timeframe.M30: "30Min", Timeframe.H1: "1Hour", Timeframe.H4: "4Hour",
             Timeframe.D1: "1Day", Timeframe.W1: "1Week"}
IEX_NOTE = "IEX venue only (free plan): real prices, volume is a fraction of the whole market"
MAX_PAGES = 20


class AlpacaProvider(MarketDataProvider):
    descriptor = ALPACA
    native_timeframes = frozenset(TIMEFRAME)

    def __init__(self, key_id: str, secret_key: str, *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.http = ProviderHTTP("alpaca", "https://data.alpaca.markets", transport=transport,
                                 headers={"APCA-API-KEY-ID": key_id,
                                          "APCA-API-SECRET-KEY": secret_key},
                                 limiter=TokenBucket.per_minute(180))

    def parse_bars(self, bars: list[dict], tf: Timeframe, now: datetime) -> list[Candle]:
        out = []
        for b in bars:
            ts = parse_rfc3339("alpaca", b["t"])
            out.append(Candle(ts=ts, open=dec("alpaca", b["o"]), high=dec("alpaca", b["h"]),
                              low=dec("alpaca", b["l"]), close=dec("alpaca", b["c"]),
                              volume=dec("alpaca", b["v"]), complete=ts + tf.duration <= now))
        return out

    async def get_candles(self, provider_symbol: str, timeframe: Timeframe, start: datetime,
                          end: datetime) -> CandleSeries:
        now = datetime.now(UTC)
        params: dict[str, object] = {"timeframe": TIMEFRAME[timeframe], "start": iso(start),
                                     "end": iso(min(end, now)), "feed": "iex",
                                     "adjustment": "split", "limit": 10000}
        candles: list[Candle] = []
        for _ in range(MAX_PAGES):
            payload = await self.http.get_json(f"/v2/stocks/{provider_symbol}/bars", params)
            if not isinstance(payload, dict):
                raise ProviderError("alpaca", "unexpected bars payload")
            candles += self.parse_bars(payload.get("bars") or [], timeframe, now)
            token = payload.get("next_page_token")
            if not token:
                break
            params["page_token"] = token
        return CandleSeries(symbol=provider_symbol, timeframe=timeframe, candles=candles,
                            provenance=Provenance(source="alpaca", feed_class=FeedClass.REALTIME,
                                                  as_of=now, note=IEX_NOTE))

    def parse_snapshot(self, provider_symbol: str, d: dict) -> Quote:
        q, t = d.get("latestQuote") or {}, d.get("latestTrade") or {}
        stamp = t.get("t") or q.get("t")
        if not stamp:
            raise ProviderError("alpaca", "snapshot without timestamps")
        return Quote(symbol=provider_symbol,
                     bid=dec("alpaca", q["bp"]) if q.get("bp") else None,
                     ask=dec("alpaca", q["ap"]) if q.get("ap") else None,
                     last=dec("alpaca", t["p"]) if t.get("p") is not None else None,
                     provenance=Provenance(source="alpaca", feed_class=FeedClass.REALTIME,
                                           as_of=parse_rfc3339("alpaca", stamp), note=IEX_NOTE))

    async def get_quote(self, provider_symbol: str) -> Quote:
        return self.parse_snapshot(provider_symbol, await self.http.get_json(
            f"/v2/stocks/{provider_symbol}/snapshot", {"feed": "iex"}))

    async def aclose(self) -> None:
        await self.http.aclose()
