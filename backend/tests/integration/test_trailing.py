"""Trailing stop-losses against the real database and Redis, driven through the same calls
the worker makes (``RiskEngine.on_quote``)."""

from __future__ import annotations

from decimal import Decimal as D

from .test_candles import make_client  # noqa: F401
from .test_paper import account, failed, paper, put_quote, tick  # noqa: F401

FILL = D("60022.002")  # ask 60010 + 2 bps slippage
TRAIL_BUY = {"symbol": "BTC/USD", "side": "buy", "type": "market", "qty": "0.5",
             "trailing_stop": {"kind": "amount", "value": "1000"}}


async def _sl(client) -> dict:
    orders = (await client.get("/api/paper/orders", params={"status": "working"})).json()
    return next(o for o in orders if o["role"] == "stop_loss")


async def test_trailing_stop_follows_new_highs_then_fills(paper):  # noqa: F811
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    r = (await client.post("/api/paper/orders", json=TRAIL_BUY)).json()
    assert r["ok"], r
    trail_check = next(c for c in r["checks"] if c["name"] == "trailing_stop")
    assert trail_check["passed"]
    pos = r["position"]
    # starts the trail distance from the actual fill, which is what risk was checked on
    assert D(pos["initial_stop"]) == FILL - 1000
    assert D(pos["initial_risk"]) == D(500)
    sl = await _sl(client)
    assert sl["trailing"] == {"kind": "amount", "value": "1000.0000000000",
                              "best_price": "60022.0020000000"}

    assert await tick(app, "BTC/USD", "60000", "60010") == 0  # below the fill: no move
    assert D((await _sl(client))["stop_price"]) == FILL - 1000
    await tick(app, "BTC/USD", "60500", "60510")  # new best bid
    assert D((await _sl(client))["stop_price"]) == D(59500)
    await tick(app, "BTC/USD", "61000", "61010")
    await tick(app, "BTC/USD", "60600", "60610")  # pull-back: the stop holds
    sl = await _sl(client)
    assert D(sl["stop_price"]) == D(60000) and D(sl["trailing"]["best_price"]) == D(61000)
    acct = await account(client)
    assert D(acct["positions"][0]["stop_loss"]) == D(60000)
    assert acct["positions"][0]["trailing_stop"]["kind"] == "amount"

    assert await tick(app, "BTC/USD", "59990", "60000") == 1  # crosses the trailed stop
    [closed] = (await client.get("/api/paper/positions", params={"status": "closed"})).json()
    assert D(closed["avg_exit"]) == D("59990") * (1 - D("0.0002"))
    assert D(closed["initial_stop"]) == FILL - 1000  # R is still measured from the start
    events = (await client.get("/api/risk/events")).json()
    trailed = [e for e in events if e["kind"] == "stop_loss.trailed"]
    # moves inside a minute are batched into one log entry; the order row holds the rest
    assert len(trailed) == 1 and trailed[0]["detail"]["to"] == "59500.0000000000"
    fill = next(e for e in events if e["kind"] == "stop_loss.filled")
    assert fill["message"].startswith("Trailing stop filled")
    assert fill["detail"]["trail"]["best_price"] == "61000.0000000000"


async def test_trailing_stop_ignores_quotes_that_could_not_fill(paper):  # noqa: F811
    """Same rule as fills: no move on delayed, simulated or stale quotes."""
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    await client.post("/api/paper/orders", json=TRAIL_BUY)
    from app.risk.engine import snap_from_quote

    for kw in ({"feed": "delayed", "delay": 900}, {"feed": "simulated"}, {"age": 120}):
        qt = await put_quote(app, "BTC/USD", "65000", "65010", **kw)
        await app.state.risk.on_quote("BTC/USD", snap_from_quote("BTC/USD", qt))
        assert D((await _sl(client))["stop_price"]) == FILL - 1000, kw


async def test_trailing_stop_is_risk_checked_at_entry(paper):  # noqa: F811
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    wide = (await client.post("/api/paper/orders", json={
        **TRAIL_BUY, "trailing_stop": {"kind": "percent", "value": "10"}})).json()
    assert not wide["ok"] and "risk_per_trade" in failed(wide)  # 6,002 risk > 1% of 100k
    huge = (await client.post("/api/paper/orders", json={
        **TRAIL_BUY, "trailing_stop": {"kind": "amount", "value": "70000"}})).json()
    assert not huge["ok"] and "trailing_stop" in failed(huge)
    both = await client.post("/api/paper/orders", json={**TRAIL_BUY, "stop_loss": "59000"})
    assert both.status_code == 422
    pct = await client.post("/api/paper/orders", json={
        **TRAIL_BUY, "trailing_stop": {"kind": "percent", "value": "60"}})
    assert pct.status_code == 422
    # short with a percentage trail: starts above the expected fill
    short = (await client.post("/api/paper/orders", json={
        **TRAIL_BUY, "side": "sell", "trailing_stop": {"kind": "percent", "value": "1"}})).json()
    assert short["ok"], short
    entry = D("59990") * (1 - D("0.0002"))
    assert D(short["position"]["initial_stop"]) == (entry * D("1.01")).quantize(D("1e-10"))
    await tick(app, "BTC/USD", "59000", "59010")  # new lowest ask
    assert D((await _sl(client))["stop_price"]) == (D("59010") * D("1.01")).quantize(D("1e-10"))


async def test_size_from_a_trailing_stop(paper):  # noqa: F811
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    r = (await client.post("/api/paper/size", json={
        "symbol": "BTC/USD", "side": "buy",
        "trailing_stop": {"kind": "amount", "value": "1000"}})).json()
    assert D(r["stop"]) == FILL - 1000
    assert D(r["qty"]) > 0 and D(r["risk_at_qty"]) <= D(1000)


async def test_turning_an_open_position_into_a_trailing_stop(paper):  # noqa: F811
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    pid = (await client.post("/api/paper/orders", json={
        "symbol": "BTC/USD", "side": "buy", "type": "market", "qty": "0.5",
        "stop_loss": "59000", "take_profit": "63000"})).json()["position"]["id"]
    url = f"/api/paper/positions/{pid}"
    trail = {"kind": "amount", "value": "800"}
    r = (await client.patch(url, json={"trailing_stop": trail, "take_profit": "63000"})).json()
    assert r["ok"], r
    assert D((await _sl(client))["stop_price"]) == D(59190)  # bid 59990 - 800
    await tick(app, "BTC/USD", "60400", "60410")
    await tick(app, "BTC/USD", "60100", "60110")
    assert D((await _sl(client))["stop_price"]) == D(59600)
    # editing only the target keeps the trailed stop (re-starting would loosen it)
    r = (await client.patch(url, json={"trailing_stop": trail, "take_profit": "64000"})).json()
    assert r["ok"], r
    sl = await _sl(client)
    assert D(sl["stop_price"]) == D(59600) and D(sl["trailing"]["best_price"]) == D(60400)
    # a different distance restarts from the current bid, and is checked like any new stop
    r = (await client.patch(url, json={"trailing_stop": {"kind": "amount", "value": "5000"},
                                       "take_profit": "64000"})).json()
    assert not r["ok"] and "risk_per_trade" in failed(r)
    assert D((await _sl(client))["stop_price"]) == D(59600)  # rejected: nothing changed
    # back to a fixed stop
    r = (await client.patch(url, json={"stop_loss": "59700", "take_profit": "64000"})).json()
    assert r["ok"], r
    sl = await _sl(client)
    assert sl["trailing"] is None
    await tick(app, "BTC/USD", "61000", "61010")
    assert D((await _sl(client))["stop_price"]) == D(59700)


async def test_starting_a_trail_needs_a_live_quote(paper):  # noqa: F811
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    pid = (await client.post("/api/paper/orders", json={
        "symbol": "BTC/USD", "side": "buy", "type": "market", "qty": "0.5",
        "stop_loss": "59000"})).json()["position"]["id"]
    await app.state.redis.delete(*[k async for k in app.state.redis.scan_iter("tv:last:*")])
    r = (await client.patch(f"/api/paper/positions/{pid}", json={
        "trailing_stop": {"kind": "percent", "value": "1"}})).json()
    assert not r["ok"] and "trailing_stop" in failed(r)
    assert D((await _sl(client))["stop_price"]) == D(59000)


async def test_worker_moves_the_trail_and_keeps_its_precheck_in_sync(paper):  # noqa: F811
    """A trail move must refresh the worker's in-memory stop, or its pre-check would miss a
    later cross of the raised stop."""
    from app.risk.engine import snap_from_quote
    from app.worker.paper import PaperWatcher

    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    await client.post("/api/paper/orders", json=TRAIL_BUY)
    watcher = PaperWatcher(app.state.risk)
    await watcher.load()
    for bid in ("61000", "60200"):  # raise the stop to 60,000, then dip near it
        qt = await put_quote(app, "BTC/USD", bid, str(D(bid) + 10))
        await watcher.on_quote("BTC/USD", qt)
    assert len((await account(client))["positions"]) == 1
    qt = await put_quote(app, "BTC/USD", "59950", "59960")  # crosses 60,000, not 59,022
    snap = snap_from_quote("BTC/USD", qt)
    assert watcher.watch is not None and watcher.watch.would_trigger("BTC/USD", snap)
    await watcher.on_quote("BTC/USD", qt)
    assert (await account(client))["positions"] == []
