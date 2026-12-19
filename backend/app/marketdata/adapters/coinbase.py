"""Coinbase Exchange public market data (no key). Real-time venue prices."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import websockets

from app.domain import Candle, CandleSeries, FeedClass, Provenance, Quote, Timeframe
from app.marketdata.adapters._util import dec, iso, parse_rfc3339, utc_from_epoch
from app.marketdata.adapters.descriptors import COINBASE
from app.marketdata.base import MarketDataProvider
from app.marketdata.http import ProviderError, ProviderHTTP
from app.marketdata.resilience import TokenBucket

GRANULARITY = {Timeframe.M1: 60, Timeframe.M5: 300, Timeframe.M15: 900, Timeframe.H1: 3600,
               Timeframe.D1: 86400}
MAX_BARS = 300


class CoinbaseProvider(MarketDataProvider):
    descriptor = COINBASE
    native_timeframes = frozenset(GRANULARITY)

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None,
                 base_url: str = "https://api.exchange.coinbase.com",
                 ws_url: str = "wss://ws-feed.exchange.coinbase.com") -> None:
        self.ws_url = ws_url
        self.http = ProviderHTTP("coinbase", base_url, transport=transport,
                                 limiter=TokenBucket(rate=8, capacity=8))

    def parse_candles(self, rows: list[list[float]], tf: Timeframe, now: datetime) -> list[Candle]:
        out = []
        for row in rows:  # [time, low, high, open, close, volume], newest first
            if not isinstance(row, list) or len(row) < 6:
                raise ProviderError("coinbase", "unexpected candle row")
            ts = utc_from_epoch(row[0])
            out.append(Candle(ts=ts, low=dec("coinbase", row[1]), high=dec("coinbase", row[2]),
                              open=dec("coinbase", row[3]), close=dec("coinbase", row[4]),
                              volume=dec("coinbase", row[5]),
                              complete=ts + tf.duration <= now))
        return sorted(out, key=lambda c: c.ts)

    async def get_candles(self, provider_symbol: str, timeframe: Timeframe, start: datetime,
                          end: datetime) -> CandleSeries:
        if timeframe not in GRANULARITY:
            raise ProviderError("coinbase", f"timeframe {timeframe} not native")
        now = datetime.now(UTC)
        step = timedelta(seconds=GRANULARITY[timeframe] * MAX_BARS)
        bars: dict[datetime, Candle] = {}
        cursor = start
        # Chunks are 300 bars; a chunk that would start in the future is rejected (HTTP 400).
        while cursor < min(end, now):
            chunk_end = min(end, cursor + step)
            rows = await self.http.get_json(
                f"/products/{provider_symbol}/candles",
                {"granularity": GRANULARITY[timeframe], "start": iso(cursor),
                 "end": iso(chunk_end)})
            if not isinstance(rows, list):
                raise ProviderError("coinbase", "unexpected candles payload")
            for c in self.parse_candles(rows, timeframe, now):
                if start <= c.ts < end:
                    bars[c.ts] = c
            cursor = chunk_end
        return CandleSeries(symbol=provider_symbol, timeframe=timeframe, candles=sorted(
            bars.values(), key=lambda c: c.ts), provenance=Provenance(
            source="coinbase", feed_class=FeedClass.REALTIME, as_of=now,
            note="Coinbase Exchange venue prices"))

    def parse_ticker(self, provider_symbol: str, d: dict) -> Quote:
        try:
            return Quote(symbol=provider_symbol, bid=dec("coinbase", d["bid"]),
                         ask=dec("coinbase", d["ask"]), last=dec("coinbase", d["price"]),
                         provenance=Provenance(source="coinbase", feed_class=FeedClass.REALTIME,
                                               as_of=parse_rfc3339("coinbase", d["time"])))
        except KeyError as exc:
            raise ProviderError("coinbase", f"ticker missing {exc}") from exc

    async def get_quote(self, provider_symbol: str) -> Quote:
        return self.parse_ticker(provider_symbol,
                                 await self.http.get_json(f"/products/{provider_symbol}/ticker"))

    def parse_ws(self, msg: dict) -> Quote | None:
        """Coinbase ``ticker`` channel message -> Quote. Other message types -> None."""
        if msg.get("type") == "error":
            raise ProviderError("coinbase", f"stream error: {msg.get('message', '?')}")
        if msg.get("type") != "ticker":
            return None
        return self.parse_ticker(msg["product_id"], {"bid": msg["best_bid"],
                                                      "ask": msg["best_ask"],
                                                      "price": msg["price"], "time": msg["time"]})

    async def stream_quotes(self, provider_symbols: list[str]) -> AsyncIterator[Quote]:
        """Yield quotes until the connection drops (then raise; the caller reconnects)."""
        async with websockets.connect(self.ws_url, open_timeout=15, ping_interval=20,
                                      max_size=2**20) as ws:
            await ws.send(json.dumps({"type": "subscribe", "product_ids": provider_symbols,
                                      "channels": ["ticker", "heartbeat"]}))
            async for raw in ws:
                q = self.parse_ws(json.loads(raw))
                if q is not None:
                    yield q

    async def aclose(self) -> None:
        await self.http.aclose()
