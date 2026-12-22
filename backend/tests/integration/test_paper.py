"""Paper trading, risk engine and journal against the real database and Redis.

Quotes are written to Redis exactly as the worker stores them; triggers are driven through
``RiskEngine.on_quote`` / ``check`` (the same calls the worker's PaperWatcher makes).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.domain import FeedClass, Provenance, Quote
from app.realtime import key_last_quote
from app.risk.engine import snap_from_quote

from .test_candles import make_client  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
async def paper(make_client):  # noqa: F811
    client, app = await make_client({})
    async with app.state.sessionmaker() as db:
        await db.execute(text("TRUNCATE paper_accounts CASCADE"))
        await db.commit()
    r = app.state.redis
    keys = [k async for k in r.scan_iter("tv:last:*")]
    if keys:
        await r.delete(*keys)
    return client, app


async def put_quote(app, symbol: str, bid: str | None, ask: str | None, *,
                    last: str | None = None, feed: str = "realtime", age: float = 0.0,
                    delay: int = 0, source: str = "coinbase") -> Quote:
    as_of = datetime.now(UTC) - timedelta(seconds=age)
    ev = {"type": "quote", "symbol": symbol, "bid": bid, "ask": ask, "last": last,
          "source": source, "feed_class": feed, "delay_seconds": delay,
          "as_of": as_of.isoformat(), "note": None}
    await app.state.redis.set(key_last_quote(symbol), json.dumps(ev), ex=300)
    return Quote(symbol=symbol, bid=D(bid) if bid else None, ask=D(ask) if ask else None,
                 last=D(last) if last else None,
                 provenance=Provenance(source=source, feed_class=FeedClass(feed),
                                       delay_seconds=delay, as_of=as_of))


async def tick(app, symbol: str, bid: str, ask: str) -> int:
    qt = await put_quote(app, symbol, bid, ask)
    return await app.state.risk.on_quote(symbol, snap_from_quote(symbol, qt))


def failed(body: dict) -> set[str]:
    return {c["name"] for c in body["checks"] if not c["passed"]}


async def account(client) -> dict:
    r = await client.get("/api/paper/account")
    assert r.status_code == 200, r.text
    return r.json()


BTC_BUY = {"symbol": "BTC/USD", "side": "buy", "type": "market", "qty": "0.5",
           "stop_loss": "59000", "take_profit": "63000"}


async def test_market_bracket_order_fills_from_the_real_quote(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    r = (await client.post("/api/paper/orders", json=BTC_BUY)).json()
    assert r["ok"], r
    assert r["position"]["entry_price"] == "60022.0020000000"  # ask + 2 bps slippage
    assert all(c["passed"] for c in r["checks"])
    acct = await account(client)
    assert acct["execution"] == {"mode": "paper", "live_trading_available": False}
    [pos] = acct["positions"]
    assert pos["stop_loss"] == "59000.0000000000" and pos["take_profit"] == "63000.0000000000"
    assert D(pos["mark"]) == 59990  # a long is marked at the bid
    assert D(pos["unrealized"]) == (D("59990") - D("60022.002")) * D("0.5")
    assert D(pos["initial_risk"]) == (D("60022.002") - 59000) * D("0.5")
    fills = (await client.get("/api/paper/fills")).json()
    assert fills[0]["quote"]["source"] == "coinbase" and fills[0]["basis"] == "quoted"
    assert fills[0]["quote"]["feed_class"] == "realtime"
    events = (await client.get("/api/risk/events")).json()
    kinds = [e["kind"] for e in events]
    assert "order.submitted" in kinds and "order.filled" in kinds
    sub = next(e for e in events if e["kind"] == "order.submitted")
    assert {c["name"] for c in sub["checks"]} >= {"risk_per_trade", "daily_loss", "exposure",
                                                  "stop_loss", "live_quote", "open_positions"}


async def test_checks_measure_from_the_slipped_fill_not_the_raw_ask(paper):
    """Regression (found live on BTC): a take-profit between the ask and the slipped market
    fill used to pass, so the entry filled through its own target and closed at once."""
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")  # fill would be 60022.002
    r = (await client.post("/api/paper/orders",
                           json={**BTC_BUY, "take_profit": "60015"})).json()
    assert not r["ok"] and failed(r) == {"take_profit"}
    tp = next(c for c in r["checks"] if c["name"] == "take_profit")
    assert D(tp["limit"]) == D("60022.002")
    # a size suggestion from the live quote passes the same checks on the same quote
    sz = (await client.post("/api/paper/size", json={"symbol": "BTC/USD", "side": "buy",
                                                    "stop": "58000"})).json()
    assert D(sz["entry"]) == D("60022.002")
    ok = (await client.post("/api/paper/orders",
                            json={**BTC_BUY, "qty": sz["qty"], "stop_loss": "58000",
                                  "take_profit": "60100"})).json()
    assert ok["ok"], failed(ok)
    risk = next(c for c in ok["checks"] if c["name"] == "risk_per_trade")
    assert D(risk["value"].strip("$")) <= 1000
    stop_entry = (await client.post("/api/paper/size", json={
        "symbol": "BTC/USD", "side": "buy", "stop": "58000", "type": "stop",
        "stop_price": "60100"})).json()
    assert D(stop_entry["entry"]) == D("60112.02")  # the stop plus slippage


async def test_rejections_are_explained_and_audited(paper):
    client, app = paper
    no_quote = (await client.post("/api/paper/orders", json=BTC_BUY)).json()
    assert not no_quote["ok"] and "live_quote" in failed(no_quote)
    await put_quote(app, "BTC/USD", "59990", "60010")
    no_stop = (await client.post("/api/paper/orders",
                                 json={**BTC_BUY, "stop_loss": None})).json()
    # without a stop the whole position value counts as risk, so both rules object
    assert failed(no_stop) == {"stop_loss", "risk_per_trade"}
    assert no_stop["order"]["status"] == "rejected"
    too_big = (await client.post("/api/paper/orders", json={**BTC_BUY, "qty": "5"})).json()
    assert "risk_per_trade" in failed(too_big)
    await put_quote(app, "BTC/USD", "59990", "60010", age=120)
    assert "live_quote" in failed((await client.post("/api/paper/orders", json=BTC_BUY)).json())
    await put_quote(app, "BTC/USD", "59990", "60010", feed="simulated")
    assert "live_quote" in failed((await client.post("/api/paper/orders", json=BTC_BUY)).json())
    assert (await account(client))["positions"] == []
    rejected = [e for e in (await client.get("/api/risk/events")).json()
                if e["kind"] == "order.rejected"]
    assert len(rejected) == 5
    bad = await client.post("/api/paper/orders", json={**BTC_BUY, "type": "limit"})
    assert bad.status_code == 422  # limit order without a limit price
    unknown = await client.post("/api/paper/orders", json={**BTC_BUY, "symbol": "NOPE"})
    assert unknown.status_code == 404


async def test_duplicate_submission_returns_the_original(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    body = {**BTC_BUY, "client_order_id": "ticket-abc-123"}
    a = (await client.post("/api/paper/orders", json=body)).json()
    b = (await client.post("/api/paper/orders", json=body)).json()
    assert a["order"]["id"] == b["order"]["id"] and b["duplicate"]
    assert len((await account(client))["positions"]) == 1


async def test_stop_loss_fills_and_cancels_the_take_profit(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    await client.post("/api/paper/orders", json=BTC_BUY)
    assert await tick(app, "BTC/USD", "59500", "59520") == 0
    assert await tick(app, "BTC/USD", "58800", "58820") == 1  # gapped through the stop
    acct = await account(client)
    assert acct["positions"] == []
    [closed] = (await client.get("/api/paper/positions", params={"status": "closed"})).json()
    exit_px = D("58800") * (1 - D("0.0002"))
    assert D(closed["avg_exit"]) == exit_px
    assert D(closed["net_pnl"]) == (exit_px - D("60022.002")) * D("0.5")
    assert D(closed["r_multiple"]) < -1  # the gap made it worse than 1R
    orders = (await client.get("/api/paper/orders")).json()
    tp = next(o for o in orders if o["role"] == "take_profit")
    assert tp["status"] == "cancelled" and tp["reason"] == "position closed (OCO)"
    assert D(acct["account"]["cash"]) == D(100_000) + D(closed["net_pnl"])
    kinds = [e["kind"] for e in (await client.get("/api/risk/events")).json()]
    assert "stop_loss.filled" in kinds


async def test_partial_close_then_take_profit(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    pid = (await client.post("/api/paper/orders", json=BTC_BUY)).json()["position"]["id"]
    await put_quote(app, "BTC/USD", "61000", "61010")
    r = (await client.post(f"/api/paper/positions/{pid}/close", json={"qty": "0.2"})).json()
    assert r["ok"], r
    pos = (await account(client))["positions"][0]
    assert pos["qty"] == "0.3000000000"
    sl = next(o for o in (await client.get("/api/paper/orders", params={"status": "working"}))
              .json() if o["role"] == "stop_loss")
    assert sl["qty"] == "0.3000000000"  # exit orders follow the remaining size
    bad = (await client.post(f"/api/paper/positions/{pid}/close", json={"qty": "1"})).json()
    assert "quantity" in failed(bad)
    assert await tick(app, "BTC/USD", "63005", "63010") == 1
    [closed] = (await client.get("/api/paper/positions", params={"status": "closed"})).json()
    assert closed["status"] == "closed" and D(closed["net_pnl"]) > 0


async def test_limit_and_stop_limit_entries_work_on_later_quotes(paper):
    client, app = paper
    await put_quote(app, "ETH/USD", "3000", "3001")
    lim = (await client.post("/api/paper/orders", json={
        "symbol": "ETH/USD", "side": "buy", "type": "limit", "qty": "1", "limit_price": "2950",
        "stop_loss": "2900"})).json()
    assert lim["ok"] and lim["order"]["status"] == "working" and lim["position"] is None
    sl = (await client.post("/api/paper/orders", json={
        "symbol": "ETH/USD", "side": "buy", "type": "stop_limit", "qty": "1",
        "stop_price": "3050", "limit_price": "3055", "stop_loss": "2900"})).json()
    assert sl["ok"] and sl["order"]["status"] == "working"
    assert await tick(app, "ETH/USD", "3060", "3061") == 0  # stop hit, limit not reachable
    armed = next(o for o in (await client.get("/api/paper/orders")).json()
                 if o["type"] == "stop_limit")
    assert armed["armed"] is True
    assert await tick(app, "ETH/USD", "3053", "3054") == 1  # back inside the limit
    assert await tick(app, "ETH/USD", "2948", "2949") == 1  # limit entry
    acct = await account(client)
    assert sorted(p["entry_price"] for p in acct["positions"]) == [
        "2949.0000000000", "3054.0000000000"]


async def test_daily_loss_lockout_blocks_entries_but_never_exits(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    pid = (await client.post("/api/paper/orders", json=BTC_BUY)).json()["position"]["id"]
    st = (await client.put("/api/risk/settings", json={"max_daily_loss_pct": "0.3"})).json()
    assert "max_daily_loss_pct" in st["applied"]  # stricter: immediate
    await app.state.risk.check()  # opens the session baseline at the current equity
    await put_quote(app, "BTC/USD", "59100", "59120")  # -$461 > 0.3% of $100k
    result = await app.state.risk.check()
    assert result["locked"] is True
    acct = await account(client)
    assert acct["lockout"]["reason"] == "daily_loss"
    blocked = (await client.post("/api/paper/orders", json={
        **BTC_BUY, "symbol": "ETH/USD", "stop_loss": "1", "take_profit": None})).json()
    assert "not_locked_out" in failed(blocked)
    sl_id = acct["positions"][0]["stop_loss_order"]
    cancel = (await client.delete(f"/api/paper/orders/{sl_id}")).json()
    assert not cancel["ok"] and "required" in cancel["message"]
    reset = await client.post("/api/paper/reset", json={"starting_balance": "50000"})
    assert reset.status_code == 409 and "lockout" in reset.json()["detail"]
    closed = (await client.post(f"/api/paper/positions/{pid}/close", json={})).json()
    assert closed["ok"], closed  # exits are always allowed
    assert (await client.post("/api/risk/settings")).status_code == 405  # no unlock route


async def test_loosening_settings_waits_for_the_session_reset(paper):
    client, app = paper
    fresh = (await client.put("/api/risk/settings", json={"max_risk_per_trade_pct": "2"})).json()
    assert fresh["scheduled"] == []  # a never-traded account applies changes at once
    await put_quote(app, "BTC/USD", "59990", "60010")
    await client.post("/api/paper/orders", json=BTC_BUY)
    r = (await client.put("/api/risk/settings", json={
        "max_risk_per_trade_pct": "5", "max_open_positions": 3,
        "require_stop_loss": False})).json()
    assert r["applied"] == ["max_open_positions"]
    assert r["scheduled"] == ["max_risk_per_trade_pct", "require_stop_loss"]
    s = (await client.get("/api/risk/settings")).json()
    assert s["values"]["max_risk_per_trade_pct"] == "2"
    assert s["pending"] == {"max_risk_per_trade_pct": "5", "require_stop_loss": False}
    assert s["pending_from"] is not None
    bad = await client.put("/api/risk/settings", json={"max_risk_per_trade_pct": "60"})
    assert bad.status_code == 422


async def test_modify_rules(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    pid = (await client.post("/api/paper/orders", json=BTC_BUY)).json()["position"]["id"]
    through = (await client.patch(f"/api/paper/positions/{pid}",
                                  json={"stop_loss": "60500", "take_profit": None})).json()
    assert "stop_loss" in failed(through)
    wide = (await client.patch(f"/api/paper/positions/{pid}",
                               json={"stop_loss": "50000", "take_profit": None})).json()
    assert "risk_per_trade" in failed(wide)
    none = (await client.patch(f"/api/paper/positions/{pid}",
                               json={"stop_loss": None, "take_profit": None})).json()
    assert "stop_loss" in failed(none)
    ok = (await client.patch(f"/api/paper/positions/{pid}",
                             json={"stop_loss": "59500", "take_profit": "64000"})).json()
    assert ok["ok"], ok
    pos = (await account(client))["positions"][0]
    assert (pos["stop_loss"], pos["take_profit"]) == ("59500.0000000000", "64000.0000000000")


async def test_fx_conversion_needs_a_live_quote(paper):
    client, app = paper
    await put_quote(app, "EUR/GBP", "0.8500", "0.8502", source="oanda")
    order = {"symbol": "EUR/GBP", "side": "buy", "type": "market", "qty": "10000",
             "stop_loss": "0.8450"}
    r = (await client.post("/api/paper/orders", json=order)).json()
    assert "fx_conversion" in failed(r)
    await put_quote(app, "GBP/USD", "1.2500", "1.2502", source="oanda")
    r = (await client.post("/api/paper/orders", json=order)).json()
    assert r["ok"], r
    pos = (await account(client))["positions"][0]
    assert pos["fx_basis"] == "live" and pos["currency"] == "GBP"


async def test_risk_events_are_append_only(paper):
    client, app = paper
    await client.put("/api/risk/settings", json={"max_open_positions": 4})
    async with app.state.sessionmaker() as db:
        with pytest.raises(Exception, match="append-only"):
            await db.execute(text("UPDATE risk_events SET message = 'edited'"))
        await db.rollback()
        with pytest.raises(Exception, match="append-only"):
            await db.execute(text("DELETE FROM risk_events"))


async def test_size_reset_equity_and_stats(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    sz = (await client.post("/api/paper/size", json={"symbol": "BTC/USD", "side": "buy",
                                                     "stop": "59000"})).json()
    assert D(sz["risk_at_qty"]) <= D(sz["risk_budget"]) == D(1000)
    sized = (await client.post("/api/paper/orders", json={**BTC_BUY, "qty": sz["qty"]})).json()
    assert sized["ok"], sized
    assert (await client.post("/api/paper/size", json={
        "symbol": "BTC/USD", "side": "buy", "stop": "61000"})).status_code == 409
    pid = sized["position"]["id"]
    await client.post(f"/api/paper/positions/{pid}/close", json={})
    stats = (await client.get("/api/paper/stats")).json()
    assert stats["trades"] == 1 and stats["losses"] == 1
    eq = (await client.get("/api/paper/equity")).json()["points"]
    assert len(eq) >= 2 and eq[0]["equity"] == "100000.0000000000"
    reset = await client.post("/api/paper/reset", json={"starting_balance": "25000"})
    assert reset.status_code == 200
    acct = await account(client)
    assert acct["account"]["equity"] == "25000.0000000000"
    assert (await client.get("/api/paper/stats")).json()["trades"] == 0


async def test_journal_entries_images_and_grouped_stats(paper):
    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    pid = (await client.post("/api/paper/orders", json=BTC_BUY)).json()["position"]["id"]
    await client.post(f"/api/paper/positions/{pid}/close", json={})
    e = (await client.put(f"/api/journal/trade-notes/{pid}", json={
        "title": "Chased it", "body": "Entered late", "setup": "breakout",
        "tags": [" FOMO ", "fomo", "late-entry"], "rating": 2})).json()
    assert e["tags"] == ["fomo", "late-entry"]
    up = await client.post(f"/api/journal/entries/{e['id']}/images", content=PNG,
                           headers={"Content-Type": "application/octet-stream"})
    assert up.status_code == 201 and up.json()["content_type"] == "image/png"
    img = await client.get(up.json()["url"])
    assert img.content == PNG and img.headers["content-type"] == "image/png"
    assert "sandbox" in img.headers["content-security-policy"]
    html = await client.post(f"/api/journal/entries/{e['id']}/images",
                             content=b"<script>alert(1)</script>",
                             headers={"Content-Type": "image/png"})
    assert html.status_code == 415  # the bytes decide, not the declared type
    big = await client.post(f"/api/journal/entries/{e['id']}/images",
                            content=PNG + b"\x00" * (5 * 1024 * 1024))
    assert big.status_code == 413
    note = (await client.post("/api/journal/notes", json={"title": "Plan",
                                                          "tags": ["fomo"]})).json()
    listing = (await client.get("/api/journal", params={"tag": "fomo"})).json()
    assert [t["entry"]["title"] for t in listing["trades"]] == ["Chased it"]
    assert [n["id"] for n in listing["notes"]] == [note["id"]]
    assert listing["trades"][0]["entry"]["images"][0]["url"] == up.json()["url"]
    losses = (await client.get("/api/journal", params={"outcome": "loss"})).json()
    assert len(losses["trades"]) == 1 and losses["notes"] == []
    groups = (await client.get("/api/journal/stats", params={"group": "tag"})).json()
    assert {g["group"] for g in groups} == {"fomo", "late-entry"}
    tags = (await client.get("/api/journal/tags")).json()
    assert tags[0] == {"tag": "fomo", "count": 2}
    assert (await client.delete(f"/api/journal/entries/{e['id']}")).status_code == 204
    assert (await client.get(up.json()["url"])).status_code == 404
    assert len((await client.get("/api/paper/positions")).json()) == 1  # trade kept


async def test_paper_routes_require_login(anon):
    for path in ("/api/paper/account", "/api/risk/settings", "/api/journal"):
        assert anon.get(path).status_code == 401
    assert anon.post("/api/paper/orders", json=BTC_BUY).status_code == 401


async def test_concurrent_orders_cannot_exceed_the_position_limit(paper):
    """The account row lock serialises decisions: parallel submissions see each other."""
    import asyncio

    client, app = paper
    await client.put("/api/risk/settings", json={"max_open_positions": 1})
    await put_quote(app, "BTC/USD", "59990", "60010")
    small = {**BTC_BUY, "qty": "0.01"}
    results = await asyncio.gather(*(client.post("/api/paper/orders", json=small)
                                     for _ in range(5)))
    bodies = [r.json() for r in results]
    assert sum(b["ok"] for b in bodies) == 1
    assert all("open_positions" in failed(b) for b in bodies if not b["ok"])
    assert len((await account(client))["positions"]) == 1


async def test_worker_watcher_executes_stops_through_the_quote_hub(paper):
    """The worker path: QuoteHub hook -> PaperWatcher pre-check -> RiskEngine.on_quote."""
    from app.worker.paper import PaperWatcher
    from app.worker.quotes import QuoteHub

    client, app = paper
    await put_quote(app, "BTC/USD", "59990", "60010")
    await client.post("/api/paper/orders", json=BTC_BUY)
    watcher = PaperWatcher(app.state.risk)
    await watcher.load()
    hub = QuoteHub(app.state.redis, app.state.sessionmaker, {},
                   extra_symbols=watcher.symbols, quote_hooks=[watcher.on_quote])
    assert "BTC/USD" in await hub.wanted()  # streamed even with no browser open
    hub.reverse = {("coinbase", "BTC-USD"): "BTC/USD"}
    q1 = (await put_quote(app, "BTC/USD", "59500", "59510")).model_copy(
        update={"symbol": "BTC-USD"})
    await hub.on_quote("coinbase", q1)
    assert len((await account(client))["positions"]) == 1
    q2 = (await put_quote(app, "BTC/USD", "58990", "59000")).model_copy(
        update={"symbol": "BTC-USD"})
    await hub.on_quote("coinbase", q2)
    assert (await account(client))["positions"] == []
    assert watcher.symbols() == set()  # nothing left to watch


async def test_entries_never_fill_on_simulated_quotes(paper):
    client, app = paper
    await put_quote(app, "ETH/USD", "3000", "3001")
    await client.post("/api/paper/orders", json={
        "symbol": "ETH/USD", "side": "buy", "type": "limit", "qty": "1", "limit_price": "2950",
        "stop_loss": "2900"})
    fake = await put_quote(app, "ETH/USD", "2900", "2901", feed="simulated")
    assert await app.state.risk.on_quote("ETH/USD", snap_from_quote("ETH/USD", fake)) == 0
    old = await put_quote(app, "ETH/USD", "2900", "2901", age=600)
    assert await app.state.risk.on_quote("ETH/USD", snap_from_quote("ETH/USD", old)) == 0
    assert (await account(client))["positions"] == []
