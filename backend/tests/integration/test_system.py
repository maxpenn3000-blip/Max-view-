import json
import time

import asyncpg
import pytest
import websockets

from .conftest import DB_URL, FAKE_OANDA_ACCOUNT, FAKE_OANDA_TOKEN, PASSWORD

PROTECTED = ["/api/system/status", "/api/meta", "/api/providers", "/api/instruments",
             "/api/layouts"]


def _pg():
    return asyncpg.connect(DB_URL.replace("+asyncpg", ""))


def test_liveness_is_public(anon):
    r = anon.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.headers["x-frame-options"] == "DENY"


def test_readiness_checks_database_and_redis(anon):
    assert anon.get("/api/health/ready").json() == {"database": True, "redis": True}


@pytest.mark.parametrize("path", PROTECTED)
def test_everything_else_requires_login(anon, path):
    assert anon.get(path).status_code == 401


async def test_wrong_password_rejected_and_audited(anon):
    assert anon.post("/api/auth/login", json={"password": "nope"}).status_code == 401
    conn = await _pg()
    n = await conn.fetchval("SELECT count(*) FROM audit_log WHERE action='auth.login_failed'")
    await conn.close()
    assert n >= 1


def test_login_sets_httponly_strict_cookie(anon):
    r = anon.post("/api/auth/login", json={"password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert anon.get("/api/auth/me").json() == {"authenticated": True}
    anon.post("/api/auth/logout")
    anon.cookies.clear()
    assert anon.get("/api/system/status").status_code == 401


def test_status_shows_every_component_healthy(client):
    deadline = time.time() + 10
    while True:
        s = client.get("/api/system/status").json()
        if s["worker"]["ok"] or time.time() > deadline:
            break
        time.sleep(0.3)
    assert s["api"]["ok"]
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parents[2] / "migrations"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    assert s["database"]["ok"] and s["database"]["migration"] == head == "0006_trailing_stops"
    assert s["database"]["instruments"] == 66
    assert s["redis"]["ok"]
    assert s["worker"]["ok"] and s["worker"]["last_heartbeat_age_s"] < 5
    assert s["execution"] == {"mode": "paper", "live_trading_available": False}


def test_api_worker_round_trip(client):
    time.sleep(0.5)
    r = client.post("/api/system/worker-ping")
    assert r.status_code == 200, r.text
    assert r.json()["ok"] and r.json()["round_trip_ms"] < 3000


def test_meta_lists_all_feed_classes_and_timeframes(client):
    m = client.get("/api/meta").json()
    assert [f["id"] for f in m["feed_classes"]] == ["realtime", "delayed", "historical",
                                                    "simulated"]
    assert m["preferred_timeframes"] == ["15m", "30m", "4h"]
    assert len(m["asset_classes"]) == 7


def test_providers_never_expose_credentials(client):
    r = client.get("/api/providers")
    assert FAKE_OANDA_TOKEN not in r.text and FAKE_OANDA_ACCOUNT not in r.text
    oanda = next(p for p in r.json() if p["id"] == "oanda")
    assert oanda["credentials_configured"] is True
    assert oanda["credential_settings"] == ["TV_OANDA_API_TOKEN", "TV_OANDA_ACCOUNT_ID"]
    paid = {p["id"]: p["status"] for p in r.json() if p["cost_tier"] == "paid"}
    assert paid == {"massive": "disabled_paid", "databento": "disabled_paid"}


@pytest.mark.parametrize("ac", ["forex", "stock", "etf", "future", "commodity", "index",
                                "crypto"])
def test_each_asset_class_is_browsable(client, ac):
    rows = client.get("/api/instruments", params={"asset_class": ac}).json()
    assert len(rows) >= 5
    assert all(r["asset_class"] == ac and "coverage" in r for r in rows)


def test_instrument_detail_and_search(client):
    assert client.get("/api/instruments/EUR/USD").json()["coverage"]["sources"][0]["provider"] \
        == "oanda"
    fut = client.get("/api/instruments/NG1!").json()
    assert fut["proxies"] == ["UNG"] and not fut["coverage"]["available_now"]
    hits = client.get("/api/instruments", params={"q": "natural gas"}).json()
    assert {"EQT", "NG1!", "NATGAS"} <= {h["symbol"] for h in hits}
    assert client.get("/api/instruments/NOPE").status_code == 404


LAYOUT = {"name": "Gas complex", "is_default": True, "config": {
    "grid": "2x2", "panes": [
        {"symbol": "NATGAS", "timeframe": "4h"}, {"symbol": "UNG", "timeframe": "30m"},
        {"symbol": "EQT", "timeframe": "15m"}, {"symbol": "XLE", "timeframe": "1D"}]}}


def test_layout_crud_roundtrip(client):
    r = client.post("/api/layouts", json=LAYOUT)
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    assert client.get(f"/api/layouts/{lid}").json()["config"]["panes"][0]["symbol"] == "NATGAS"
    second = client.post("/api/layouts", json=LAYOUT | {"name": "Second"}).json()
    layouts = client.get("/api/layouts").json()
    assert [x["id"] for x in layouts if x["is_default"]] == [second["id"]]  # one default
    upd = LAYOUT | {"name": "Renamed", "is_default": False}
    assert client.put(f"/api/layouts/{lid}", json=upd).json()["name"] == "Renamed"
    assert client.delete(f"/api/layouts/{lid}").status_code == 204
    assert client.get(f"/api/layouts/{lid}").status_code == 404


def test_layout_validation(client):
    bad_grid = LAYOUT | {"config": LAYOUT["config"] | {"grid": "1x1"}}
    assert client.post("/api/layouts", json=bad_grid).status_code == 422
    panes = [{"symbol": "FAKE", "timeframe": "1h"}]
    bad_sym = LAYOUT | {"config": {"grid": "1x1", "panes": panes}}
    assert client.post("/api/layouts", json=bad_sym).status_code == 422
    bad_tf = LAYOUT | {"config": {"grid": "1x1", "panes": [{"symbol": "SPY", "timeframe": "2h"}]}}
    assert client.post("/api/layouts", json=bad_tf).status_code == 422


DRAWN_PANE = {
    "symbol": "BTC/USD", "timeframe": "15m",
    "indicators": [{"type": "ema", "period": 50, "color": "#3366ff"}, {"type": "rsi"}],
    "drawings": [
        {"id": "d1", "type": "trendline", "points": [{"t": 1765000000, "p": "91000.5"},
                                                     {"t": 1765090000, "p": "93000"}]},
        {"id": "d2", "type": "hline", "points": [{"t": 1765000000, "p": "90000"}],
         "text": "weekly low"}],
    "analysis": {"modules": ["fvg", "structure"], "show_invalidated": True}}


def test_layout_keeps_indicators_drawings_and_analysis_settings(client):
    body = {"name": "Drawn", "config": {"grid": "1x1", "panes": [DRAWN_PANE]}}
    r = client.post("/api/layouts", json=body)
    assert r.status_code == 201, r.text
    pane = client.get(f"/api/layouts/{r.json()['id']}").json()["config"]["panes"][0]
    assert pane["drawings"][0]["points"][0] == {"t": 1765000000, "p": "91000.5"}
    assert pane["drawings"][1]["text"] == "weekly low"
    assert pane["indicators"][1] == {"type": "rsi", "period": None, "color": None}
    assert pane["analysis"] == {"enabled": True, "modules": ["fvg", "structure"],
                                "show_invalidated": True, "max_per_kind": 3}
    # Old layouts without the new fields still load, with analysis defaults.
    old = client.post("/api/layouts", json=LAYOUT | {"name": "Old"}).json()
    assert old["config"]["panes"][0]["analysis"]["enabled"] is True
    for bad in ({"drawings": [{"id": "x", "type": "hline", "points": []}]},
                {"drawings": [{"id": "x", "type": "pentagram",
                               "points": [{"t": 1, "p": "1"}]}]},
                {"indicators": [{"type": "sma", "period": 0}]},
                {"indicators": [{"type": "rsi", "color": "red; x"}]},
                {"analysis": {"modules": ["astrology"]}}):
        pane = DRAWN_PANE | bad
        r = client.post("/api/layouts", json={"name": "Bad",
                                              "config": {"grid": "1x1", "panes": [pane]}})
        assert r.status_code == 422, bad
    for lay in client.get("/api/layouts").json():
        if lay["name"] in ("Drawn", "Old"):
            client.delete(f"/api/layouts/{lay['id']}")


async def test_database_rejects_candles_without_valid_provenance():
    conn = await _pg()
    iid = await conn.fetchval("SELECT id FROM instruments WHERE symbol='EUR/USD'")
    ins = ("INSERT INTO candles (instrument_id,timeframe,source,ts,open,high,low,close,"
           "feed_class) VALUES ($1,'15m','oanda',now(),$2,$3,$4,$5,$6)")
    try:
        await conn.execute(ins, iid, 1.0, 1.2, 0.9, 1.1, "realtime")
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(ins, iid, 1.0, 1.2, 0.9, 1.1, "made_up")
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(ins, iid, 1.0, 0.95, 0.9, 1.1, "realtime")  # high < close
    finally:
        await conn.execute("DELETE FROM candles")
        await conn.close()


async def test_audit_log_is_append_only():
    conn = await _pg()
    try:
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("UPDATE audit_log SET actor='x'")
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("DELETE FROM audit_log")
    finally:
        await conn.close()


async def test_websocket_requires_auth(server):
    url = server.replace("http", "ws") + "/ws/events"
    with pytest.raises(websockets.InvalidStatus) as exc:  # rejected before the handshake
        async with websockets.connect(url):
            pass
    assert exc.value.response.status_code == 403



async def test_websocket_streams_worker_heartbeats(server, client):
    url = server.replace("http", "ws") + "/ws/events"
    cookie = f"tv_session={client.cookies['tv_session']}"
    async with websockets.connect(url, additional_headers={"Cookie": cookie}) as ws:
        hello = json.loads(await ws.recv())
        assert hello["type"] == "hello"
        seen = []
        deadline = time.time() + 5
        while time.time() < deadline and len(seen) < 2:
            evt = json.loads(await ws.recv())
            if evt["type"] == "worker.heartbeat":
                seen.append(evt["seq"])
        assert len(seen) == 2 and seen[1] > seen[0]


async def test_websocket_churn_releases_redis_subscriptions(server, client):
    """Regression: dropped sockets leaked Redis subscriptions until the pool ran out."""
    import redis.asyncio as aioredis

    from .conftest import REDIS_URL

    url = server.replace("http", "ws") + "/ws/events"
    headers = {"Cookie": f"tv_session={client.cookies['tv_session']}"}
    for i in range(60):  # far more than the pool would tolerate if each leaked
        ws = await websockets.connect(url, additional_headers=headers)
        if i % 2:
            await ws.recv()  # half read the hello first, half drop immediately
        ws.transport.abort()
    r = aioredis.from_url(REDIS_URL)
    try:
        deadline = time.time() + 10
        while True:
            subs = dict(await r.pubsub_numsub("tv:events"))[b"tv:events"]
            if subs == 0 or time.time() > deadline:
                break
            await __import__("asyncio").sleep(0.2)
    finally:
        await r.aclose()
    assert subs == 0
    assert client.get("/api/system/status").json()["api"]["websocket_clients"] == 0
    async with websockets.connect(url, additional_headers=headers) as ws:  # still works
        assert json.loads(await ws.recv())["type"] == "hello"


async def test_websocket_client_cap(server, client):
    from app.api.routes.ws import MAX_CLIENTS

    url = server.replace("http", "ws") + "/ws/events"
    headers = {"Cookie": f"tv_session={client.cookies['tv_session']}"}
    open_ = [await websockets.connect(url, additional_headers=headers)
             for _ in range(MAX_CLIENTS)]
    for ws in open_:
        await ws.recv()
    with pytest.raises(websockets.InvalidStatus):
        async with websockets.connect(url, additional_headers=headers):
            pass
    for ws in open_:
        await ws.close()


def test_layout_keeps_tug_view_and_levels(client):
    pane = {"symbol": "BTC/USD", "timeframe": "15m", "view": "tug",
            "levels": {"entry": 97000.5, "stop": 96500, "target": None}}
    body = {"name": "Tug", "config": {"grid": "1x1", "panes": [pane]}}
    r = client.post("/api/layouts", json=body)
    assert r.status_code == 201, r.text
    got = client.get(f"/api/layouts/{r.json()['id']}").json()["config"]["panes"][0]
    assert got["view"] == "tug"
    assert got["levels"] == {"entry": 97000.5, "stop": 96500, "target": None}
    old = client.post("/api/layouts", json=LAYOUT).json()  # older layouts default to candles
    assert old["config"]["panes"][0]["view"] == "candles"
    for bad in ({"view": "renko"}, {"levels": {"entry": -1}}, {"levels": {"entry": "nan"}},
                {"levels": {"size": 2}}):
        body = {"name": "Bad", "config": {"grid": "1x1", "panes": [pane | bad]}}
        assert client.post("/api/layouts", json=body).status_code == 422, bad
