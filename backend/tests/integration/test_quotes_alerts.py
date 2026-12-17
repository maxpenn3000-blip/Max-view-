"""Quote hub + alerts against real Postgres/Redis. Stub streams are test fixtures only."""

from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import UTC, datetime
from decimal import Decimal

import asyncpg
import pytest
import websockets
from redis.asyncio import Redis

from app.domain import FeedClass, Provenance, Quote
from app.marketdata.adapters.descriptors import COINBASE, KRAKEN
from app.marketdata.base import MarketDataProvider
from app.persistence.db import make_engine, make_sessionmaker
from app.realtime import CHANNEL_EVENTS, KEY_QUOTE_INTEREST, key_last_quote
from app.worker.quotes import QuoteHub

from .conftest import DB_URL, PASSWORD, REDIS_URL


class StubStream(MarketDataProvider):
    def __init__(self, descriptor, *, broken=False):
        self.descriptor, self.broken = descriptor, broken
        self.queue: asyncio.Queue[Quote] = asyncio.Queue()
        self.subscribed: list[list[str]] = []

    async def stream_quotes(self, provider_symbols):
        self.subscribed.append(provider_symbols)
        if self.broken:
            raise ConnectionError("venue unreachable")
        while True:
            yield await self.queue.get()


def quote(psym, last, source="coinbase", feed=FeedClass.REALTIME):
    return Quote(symbol=psym, last=Decimal(last), provenance=Provenance(
        source=source, feed_class=feed, as_of=datetime.now(UTC),
        delay_seconds=0 if feed is not FeedClass.DELAYED else 60))


async def _pg():
    return await asyncpg.connect(DB_URL.replace("+asyncpg", ""))


async def _wait(pred, within=5.0):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if await pred():
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.fixture
async def hub_env(migrated_db):
    redis = Redis.from_url(REDIS_URL, decode_responses=True)
    engine = make_engine(DB_URL)
    sm = make_sessionmaker(engine)
    conn = await _pg()
    await conn.execute("UPDATE alerts SET status='cancelled' WHERE status='active'")
    await redis.delete(KEY_QUOTE_INTEREST, key_last_quote("BTC/USD"))
    yield redis, sm, conn
    await conn.execute("UPDATE alerts SET status='cancelled' WHERE status='active'")
    await conn.close()
    await engine.dispose()
    await redis.aclose()


async def _alert(conn, symbol, direction, price):
    return await conn.fetchval(
        "INSERT INTO alerts (instrument_id, direction, price) SELECT id, $2, $3 FROM instruments "
        "WHERE symbol=$1 RETURNING id", symbol, direction, Decimal(price))


async def test_hub_streams_wanted_symbols_and_triggers_alerts_once(hub_env):
    redis, sm, conn = hub_env
    cb = StubStream(COINBASE)
    hub = QuoteHub(redis, sm, {"coinbase": cb}, refresh_seconds=0.05, publish_min_interval=0)
    up = await _alert(conn, "BTC/USD", "above", "100")
    down = await _alert(conn, "BTC/USD", "below", "90")
    pubsub = redis.pubsub()
    await pubsub.subscribe(CHANNEL_EVENTS)
    stop = asyncio.Event()
    task = asyncio.create_task(hub.run(stop))
    try:
        assert await _wait(lambda: asyncio.sleep(0, bool(cb.subscribed)))
        assert cb.subscribed[0] == ["BTC-USD"]  # wanted because of the active alerts
        for p in ("98", "99", "101", "99", "102"):  # crosses 100 twice: must fire once
            await cb.queue.put(quote("BTC-USD", p))
        # A simulated price must never trigger, even across the level.
        await cb.queue.put(quote("BTC-USD", "80", feed=FeedClass.SIMULATED))

        async def fired():
            return await conn.fetchval("SELECT status FROM alerts WHERE id=$1", up) == "triggered"
        assert await _wait(fired)
        await asyncio.sleep(0.3)
        row = await conn.fetchrow("SELECT * FROM alerts WHERE id=$1", up)
        assert row["trigger_price"] == Decimal("101") and row["trigger_source"] == "coinbase"
        assert row["trigger_feed_class"] == "realtime"
        assert await conn.fetchval("SELECT status FROM alerts WHERE id=$1", down) == "active"
        n = await conn.fetchval("SELECT count(*) FROM audit_log WHERE action='alert.triggered' "
                                "AND (detail->>'alert_id')::int=$1", up)
        assert n == 1

        events = []
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if m:
                events.append(json.loads(m["data"]))
        quotes = [e for e in events if e["type"] == "quote"]
        assert [e["last"] for e in quotes][:5] == ["98", "99", "101", "99", "102"]
        assert all(e["symbol"] == "BTC/USD" and e["source"] == "coinbase" for e in quotes)
        trig = [e for e in events if e["type"] == "alert.triggered"]
        assert len(trig) == 1 and trig[0]["id"] == up and trig[0]["price"] == "101"
        last = json.loads(await redis.get(key_last_quote("BTC/USD")))
        assert last["last"] == "80" and last["feed_class"] == "simulated"
    finally:
        stop.set()
        await task
        await pubsub.aclose()


async def test_hub_fails_over_when_primary_stream_is_down(hub_env, monkeypatch):
    import app.worker.quotes as q

    monkeypatch.setattr(q, "backoff_delays", lambda **_: iter(lambda: 0.01, None))
    redis, sm, conn = hub_env
    cb, kr = StubStream(COINBASE, broken=True), StubStream(KRAKEN)
    hub = QuoteHub(redis, sm, {"coinbase": cb, "kraken": kr}, refresh_seconds=0.05,
                   publish_min_interval=0)
    await redis.zadd(KEY_QUOTE_INTEREST, {"BTC/USD": time.time() + 30})
    stop = asyncio.Event()
    task = asyncio.create_task(hub.run(stop))
    try:
        assert await _wait(lambda: asyncio.sleep(0, bool(kr.subscribed)))
        assert len(cb.subscribed) >= 3 and kr.subscribed[0] == ["BTC/USD"]
        await kr.queue.put(quote("BTC/USD", "100", source="kraken"))

        async def got():
            v = await redis.get(key_last_quote("BTC/USD"))
            return v and json.loads(v)["source"] == "kraken"
        assert await _wait(got)
    finally:
        stop.set()
        await task
        await redis.delete(KEY_QUOTE_INTEREST)


async def test_expired_interest_is_dropped(hub_env):
    redis, sm, _ = hub_env
    hub = QuoteHub(redis, sm, {"coinbase": StubStream(COINBASE)})
    await hub.load_mappings()
    await redis.zadd(KEY_QUOTE_INTEREST, {"BTC/USD": time.time() - 1, "ETH/USD": time.time() + 30})
    assert await hub.wanted() == {"ETH/USD"}
    assert hub.plan(await hub.wanted()) == {"coinbase": frozenset({"ETH-USD"})}
    # Index levels from FRED are not live quotes; nothing is planned for them.
    assert hub.plan({"US10Y"}) == {}
    await redis.delete(KEY_QUOTE_INTEREST)


# --------------------------------------------------------------------- API
def test_alert_crud_validation_and_audit(client):
    bad = [{"symbol": "NOPE", "direction": "above", "price": "1"},
           {"symbol": "BTC/USD", "direction": "sideways", "price": "1"},
           {"symbol": "BTC/USD", "direction": "above", "price": "-5"}]
    for b in bad:
        assert client.post("/api/alerts", json=b).status_code == 422
    r = client.post("/api/alerts", json={"symbol": "EUR/USD", "direction": "below",
                                         "price": "1.0500", "note": "test"})
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["status"] == "active" and a["symbol"] == "EUR/USD" and a["trigger_price"] is None
    ids = [x["id"] for x in client.get("/api/alerts", params={"status": "active"}).json()]
    assert a["id"] in ids
    assert client.delete(f"/api/alerts/{a['id']}").status_code == 204
    got = next(x for x in client.get("/api/alerts").json() if x["id"] == a["id"])
    assert got["status"] == "cancelled"
    assert client.delete("/api/alerts/999999").status_code == 404

    async def audited():
        conn = await _pg()
        rows = await conn.fetch("SELECT action FROM audit_log WHERE detail->>'alert_id'=$1",
                                str(a["id"]))
        await conn.close()
        return sorted(r["action"] for r in rows)
    assert asyncio.run(audited()) == ["alert.cancelled", "alert.created"]


def test_last_quotes_endpoint_returns_null_when_unknown(client):
    assert client.get("/api/quotes/last", params={"symbols": "AAPL"}).json() == {"AAPL": None}


async def test_ws_subscribe_registers_interest_for_known_symbols_only(server):
    import httpx

    async with httpx.AsyncClient(base_url=server) as c:
        await c.post("/api/auth/login", json={"password": PASSWORD})
        cookie = f"tv_session={c.cookies['tv_session']}"
    url = server.replace("http", "ws") + "/ws/events"
    redis = Redis.from_url(REDIS_URL, decode_responses=True)
    try:
        async with websockets.connect(url, additional_headers={"Cookie": cookie}) as ws:
            assert json.loads(await ws.recv())["type"] == "hello"
            await ws.send(json.dumps({"op": "subscribe", "symbols": ["AAPL", "NOT-REAL", 5]}))
            await ws.send("[1,2]")  # junk is ignored, connection stays up
            while (m := json.loads(await ws.recv()))["type"] != "subscribed":
                pass
            assert m["symbols"] == ["AAPL"]
            score = await redis.zscore(KEY_QUOTE_INTEREST, "AAPL")
            assert score and score > time.time() + 30
            assert await redis.zscore(KEY_QUOTE_INTEREST, "NOT-REAL") is None
    finally:
        await redis.zrem(KEY_QUOTE_INTEREST, "AAPL")
        await redis.aclose()


@pytest.mark.skipif(not os.environ.get("TV_LIVE_TESTS"), reason="set TV_LIVE_TESTS=1")
async def test_live_btc_quote_reaches_the_browser_socket(server):
    import httpx

    async with httpx.AsyncClient(base_url=server) as c:
        await c.post("/api/auth/login", json={"password": PASSWORD})
        cookie = f"tv_session={c.cookies['tv_session']}"
    url = server.replace("http", "ws") + "/ws/events"
    from app.marketdata.adapters.coinbase import CoinbaseProvider
    from app.marketdata.adapters.kraken import KrakenProvider

    redis = Redis.from_url(REDIS_URL, decode_responses=True)
    engine = make_engine(DB_URL)
    providers = {"coinbase": CoinbaseProvider(), "kraken": KrakenProvider()}
    hub = QuoteHub(redis, make_sessionmaker(engine), providers, refresh_seconds=0.5)
    stop = asyncio.Event()
    task = asyncio.create_task(hub.run(stop))
    try:
        async with websockets.connect(url, additional_headers={"Cookie": cookie}) as ws:
            await ws.send(json.dumps({"op": "subscribe", "symbols": ["BTC/USD"]}))

            async def first_quote():
                while True:
                    m = json.loads(await ws.recv())
                    if m["type"] == "quote" and m["symbol"] == "BTC/USD":
                        return m
            m = await asyncio.wait_for(first_quote(), 30)
    finally:
        stop.set()
        await task
        for p in providers.values():
            await p.aclose()
        await engine.dispose()
        await redis.aclose()
    assert m["source"] in ("coinbase", "kraken") and m["feed_class"] == "realtime"
    assert Decimal(m["last"]) > 0
