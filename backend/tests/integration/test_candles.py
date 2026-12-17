"""Candle service against real Postgres/Redis with stub adapters (deterministic, offline).

Stub bars are test fixtures only; they never reach the running application.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from app.core.config import Settings
from app.domain import Candle, CandleSeries, FeedClass, Provenance, Timeframe
from app.marketdata.adapters.descriptors import COINBASE, KRAKEN
from app.marketdata.base import MarketDataProvider
from app.marketdata.http import ProviderError
from app.marketdata.service import find_gaps, missing_ranges

from .conftest import PASSWORD, _env

T0 = datetime(2026, 12, 1, tzinfo=UTC)


class StubProvider(MarketDataProvider):
    """Serves bars from a fixed table, records every request, can be told to fail."""

    def __init__(self, descriptor, native, bars: dict[datetime, Candle], *, fail=False,
                 history_limit=None):
        self.descriptor, self.native_timeframes = descriptor, frozenset(native)
        self.bars, self.fail, self.calls = bars, fail, []
        self.history_limit_bars = history_limit

    async def get_candles(self, provider_symbol, timeframe, start, end):
        self.calls.append((provider_symbol, timeframe, start, end))
        if self.fail:
            raise ProviderError(self.descriptor.id, "HTTP 503", status=503)
        now = datetime.now(UTC)
        cs = [c.model_copy(update={"complete": c.ts + timeframe.duration <= now})
              for ts, c in sorted(self.bars.items()) if start <= ts < end]
        return CandleSeries(symbol=provider_symbol, timeframe=timeframe, candles=cs,
                            provenance=Provenance(source=self.descriptor.id,
                                                  feed_class=FeedClass.REALTIME, as_of=now))


def bars_15m(start: datetime, n: int, skip: set[int] = frozenset()) -> dict[datetime, Candle]:
    out = {}
    for i in range(n):
        if i in skip:
            continue
        ts = start + i * timedelta(minutes=15)
        p = Decimal(100 + i)
        out[ts] = Candle(ts=ts, open=p, high=p + 2, low=p - 1, close=p + 1, volume=Decimal(i))
    return out


# --------------------------------------------------------------------- pure helpers
def test_missing_ranges():
    a, b = T0, T0 + timedelta(hours=10)
    h = timedelta(hours=1)
    assert missing_ranges((a, b), []) == [(a, b)]
    assert missing_ranges((a, b), [(a - h, b + h)]) == []
    assert missing_ranges((a, b), [(a + h, a + 2 * h), (a + 5 * h, b)]) == [
        (a, a + h), (a + 2 * h, a + 5 * h)]


def test_find_gaps_reports_missing_bars():
    bars = sorted(bars_15m(T0, 6, skip={2, 3}).values(), key=lambda c: c.ts)
    assert find_gaps(bars, Timeframe.M15) == [(T0 + timedelta(minutes=30),
                                               T0 + timedelta(minutes=60))]


# --------------------------------------------------------------------- service + API
@pytest.fixture
async def make_client(migrated_db):
    from app.main import create_app

    os.environ.update({k: v for k, v in _env().items() if k.startswith("TV_")})
    stack = []

    async def factory(providers):
        app = create_app(Settings(), providers=providers)
        ctx = app.router.lifespan_context(app)
        await ctx.__aenter__()
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                   base_url="http://test")
        stack.append((ctx, client))
        r = await client.post("/api/auth/login", json={"password": PASSWORD})
        assert r.status_code == 200
        # Each test starts with an empty cache.
        async with app.state.sessionmaker() as db:
            from sqlalchemy import text
            await db.execute(text("TRUNCATE candles, candle_fetches"))
            await db.commit()
        return client, app

    yield factory
    for ctx, client in stack:
        await client.aclose()
        await ctx.__aexit__(None, None, None)


def _recent_bars(n=200, skip=frozenset()):
    now = datetime.now(UTC)
    start = now - timedelta(minutes=15 * n)
    start = start.replace(minute=start.minute - start.minute % 15, second=0, microsecond=0)
    return bars_15m(start, n + 2, skip)


async def test_candles_are_cached_and_only_the_tail_is_refetched(make_client):
    cb = StubProvider(COINBASE, [Timeframe.M15], _recent_bars())
    client, _ = await make_client({"coinbase": cb})
    r1 = (await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": "15m",
                                                     "limit": 100})).json()
    assert r1["kind"] == "candles" and r1["source"] == "coinbase"
    assert len(r1["candles"]) == 100 and r1["derived_from"] is None
    assert r1["provenance"]["feed_class"] == "realtime"
    assert r1["candles"][-1]["complete"] is False  # the forming bar is labelled as such
    first_calls = len(cb.calls)

    r2 = (await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": "15m",
                                                     "limit": 100})).json()
    assert r2["candles"] == r1["candles"]
    assert len(cb.calls) == first_calls + 1  # only the live tail
    tail = cb.calls[-1]
    assert tail[3] - tail[2] <= timedelta(minutes=45)
    assert r2["cache"]["cached_bars"] >= 95


async def test_30m_is_aggregated_from_real_15m_bars(make_client):
    cb = StubProvider(COINBASE, [Timeframe.M15], _recent_bars())
    client, _ = await make_client({"coinbase": cb})
    r = (await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": "30m",
                                                    "limit": 20})).json()
    assert r["derived_from"] == "15m"
    assert any("built from 15m" in n for n in r["notes"])
    for c in r["candles"]:
        assert datetime.fromtimestamp(c["t"], UTC).minute in (0, 30)
    # Volume = sum of the two real 15m bars, open/close from the first/last.
    src = {int(ts.timestamp()): b for ts, b in cb.bars.items()}
    c = r["candles"][-3]
    a, b = src[c["t"]], src[c["t"] + 900]
    assert Decimal(c["o"]) == a.open and Decimal(c["c"]) == b.close
    assert Decimal(c["v"]) == a.volume + b.volume


async def test_failover_to_kraken_is_disclosed(make_client):
    cb = StubProvider(COINBASE, [Timeframe.M15], {}, fail=True)
    kr = StubProvider(KRAKEN, [Timeframe.M15], _recent_bars(), history_limit=720)
    client, _ = await make_client({"coinbase": cb, "kraken": kr})
    r = (await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": "15m",
                                                    "limit": 50})).json()
    assert r["source"] == "kraken" and r["provenance"]["source"] == "kraken"
    assert r["attempts"] == [{"source": "coinbase", "error": "coinbase: HTTP 503"}]
    assert "Served from kraken" in r["notes"][0]
    assert kr.calls[0][0] == "BTC/USD"  # Kraken's own symbol


async def test_kraken_history_limit_is_disclosed(make_client):
    kr = StubProvider(KRAKEN, [Timeframe.M15], _recent_bars(), history_limit=720)
    client, _ = await make_client({"kraken": kr})
    r = (await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": "4h",
                                                    "limit": 500})).json()
    assert any("at most the latest 720" in n for n in r["notes"])


async def test_all_sources_failing_returns_502_and_no_prices(make_client):
    cb = StubProvider(COINBASE, [Timeframe.M15], {}, fail=True)
    kr = StubProvider(KRAKEN, [Timeframe.M15], {}, fail=True)
    client, _ = await make_client({"coinbase": cb, "kraken": kr})
    r = await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": "15m"})
    assert r.status_code == 502
    body = r.json()
    assert [a["source"] for a in body["attempts"]] == ["coinbase", "kraken"]
    assert "candles" not in body


async def test_gaps_are_reported_not_filled(make_client):
    cb = StubProvider(COINBASE, [Timeframe.M15], _recent_bars(skip={150, 151, 152}))
    client, _ = await make_client({"coinbase": cb})
    r = (await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": "15m",
                                                    "limit": 120})).json()
    assert len(r["gaps"]) == 1
    ts = [c["t"] for c in r["candles"]]
    assert len(ts) == len(set(ts))
    gap_start = datetime.fromisoformat(r["gaps"][0][0]).timestamp()
    assert int(gap_start) not in ts


async def test_instrument_without_ready_source_says_so(make_client):
    client, _ = await make_client({})  # nothing ready
    r = (await client.get("/api/candles", params={"symbol": "CL1!", "tf": "1D"})).json()
    assert r["kind"] == "unavailable" and r["candles"] == []
    r = (await client.get("/api/candles", params={"symbol": "WTI", "tf": "1D"})).json()
    assert r["kind"] == "unavailable" and "CL1!" in r["proxies"]


async def test_unknown_symbol_and_bad_timeframe(make_client):
    client, _ = await make_client({})
    assert (await client.get("/api/candles", params={"symbol": "NOPE"})).status_code == 404
    assert (await client.get("/api/candles", params={"symbol": "BTC/USD",
                                                      "tf": "2h"})).status_code == 422


async def test_candles_require_login(make_client):
    client, _ = await make_client({})
    client.cookies.clear()
    assert (await client.get("/api/candles", params={"symbol": "BTC/USD"})).status_code == 401


@pytest.mark.skipif(not os.environ.get("TV_LIVE_TESTS"), reason="set TV_LIVE_TESTS=1")
async def test_live_coinbase_and_kraken(make_client):
    from app.marketdata.adapters.coinbase import CoinbaseProvider
    from app.marketdata.adapters.kraken import KrakenProvider

    client, _ = await make_client({"coinbase": CoinbaseProvider(), "kraken": KrakenProvider()})
    for tf in ("15m", "30m", "4h", "1W"):
        r = (await client.get("/api/candles", params={"symbol": "BTC/USD", "tf": tf,
                                                        "limit": 50})).json()
        assert r["kind"] == "candles" and len(r["candles"]) >= 10, (tf, r.get("notes"))
