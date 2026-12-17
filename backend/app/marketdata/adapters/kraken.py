"""Kraken public market data (no key). Real-time venue prices; REST history is
limited to the most recent 720 bars per interval."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import websockets

from app.domain import Candle, CandleSeries, FeedClass, Provenance, Quote, Timeframe
from app.marketdata.adapters._util import dec, parse_rfc3339, utc_from_epoch
from app.marketdata.adapters.descriptors import KRAKEN
from app.marketdata.base import MarketDataProvider
from app.marketdata.http import ProviderError, ProviderHTTP
from app.marketdata.resilience import TokenBucket

# Weekly bars are aggregated from daily ones so week boundaries match the rest of the app.
INTERVAL = {Timeframe.M1: 1, Timeframe.M5: 5, Timeframe.M15: 15, Timeframe.M30: 30,
            Timeframe.H1: 60, Timeframe.H4: 240, Timeframe.D1: 1440}


class KrakenProvider(MarketDataProvider):
    descriptor = KRAKEN
    native_timeframes = frozenset(INTERVAL)
    history_limit_bars = 720

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None,
                 base_url: str = "https://api.kraken.com",
                 ws_url: str = "wss://ws.kraken.com/v2") -> None:
        self.ws_url = ws_url
        self.http = ProviderHTTP("kraken", base_url, transport=transport,
                                 limiter=TokenBucket(rate=1, capacity=3))

    @staticmethod
    def _result(payload: dict) -> dict:
        if not isinstance(payload, dict) or payload.get("error"):
            detail = payload.get("error") if isinstance(payload, dict) else "bad payload"
            raise ProviderError("kraken", f"API error {detail}")
        return payload["result"]

    def parse_ohlc(self, payload: dict, tf: Timeframe, now: datetime) -> list[Candle]:
        result = self._result(payload)
        rows = next((v for k, v in result.items() if k != "last"), [])
        out = []
        for row in rows:  # [time, open, high, low, close, vwap, volume, count]
            ts = utc_from_epoch(row[0])
            out.append(Candle(ts=ts, open=dec("kraken", row[1]), high=dec("kraken", row[2]),
                              low=dec("kraken", row[3]), close=dec("kraken", row[4]),
                              volume=dec("kraken", row[6]), complete=ts + tf.duration <= now))
        return out

    async def get_candles(self, provider_symbol: str, timeframe: Timeframe, start: datetime,
                          end: datetime) -> CandleSeries:
        if timeframe not in INTERVAL:
            raise ProviderError("kraken", f"timeframe {timeframe} not native")
        now = datetime.now(UTC)
        payload = await self.http.get_json("/0/public/OHLC", {
            "pair": provider_symbol, "interval": INTERVAL[timeframe],
            "since": int(start.timestamp()) - 1})
        candles = [c for c in self.parse_ohlc(payload, timeframe, now) if start <= c.ts < end]
        return CandleSeries(symbol=provider_symbol, timeframe=timeframe, candles=candles,
                            provenance=Provenance(source="kraken", feed_class=FeedClass.REALTIME,
                                                  as_of=now, note="Kraken venue prices"))

    def parse_ticker(self, provider_symbol: str, payload: dict, received: datetime) -> Quote:
        t = next(iter(self._result(payload).values()))
        return Quote(symbol=provider_symbol, ask=dec("kraken", t["a"][0]),
                     bid=dec("kraken", t["b"][0]), last=dec("kraken", t["c"][0]),
                     provenance=Provenance(source="kraken", feed_class=FeedClass.REALTIME,
                                           as_of=received,
                                           note="REST ticker has no timestamp; time of receipt"))

    async def get_quote(self, provider_symbol: str) -> Quote:
        payload = await self.http.get_json("/0/public/Ticker", {"pair": provider_symbol})
        return self.parse_ticker(provider_symbol, payload, datetime.now(UTC))

    def parse_ws(self, msg: dict) -> list[Quote]:
        """Kraken WS v2 ``ticker`` snapshot/update -> Quotes (venue timestamp)."""
        if msg.get("method") == "subscribe" and msg.get("success") is False:
            raise ProviderError("kraken", f"stream error: {msg.get('error', '?')}")
        if msg.get("channel") != "ticker" or msg.get("type") not in ("snapshot", "update"):
            return []
        out = []
        for t in msg.get("data") or []:
            out.append(Quote(symbol=t["symbol"], bid=dec("kraken", t["bid"]),
                             ask=dec("kraken", t["ask"]), last=dec("kraken", t["last"]),
                             provenance=Provenance(
                                 source="kraken", feed_class=FeedClass.REALTIME,
                                 as_of=parse_rfc3339("kraken", t["timestamp"])
                                 if t.get("timestamp") else datetime.now(UTC))))
        return out

    async def stream_quotes(self, provider_symbols: list[str]) -> AsyncIterator[Quote]:
        async with websockets.connect(self.ws_url, open_timeout=15, ping_interval=20,
                                      max_size=2**20) as ws:
            await ws.send(json.dumps({"method": "subscribe", "params": {
                "channel": "ticker", "symbol": provider_symbols}}))
            async for raw in ws:
                for q in self.parse_ws(json.loads(raw, parse_float=Decimal)):
                    yield q

    async def aclose(self) -> None:
        await self.http.aclose()
