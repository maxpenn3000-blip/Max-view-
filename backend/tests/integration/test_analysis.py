"""Analysis API and detection audit trail against real Postgres, with stub candles."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.domain import Candle, Timeframe
from app.marketdata.adapters.descriptors import COINBASE

from .test_candles import StubProvider, make_client  # noqa: F401  (fixture re-export)

REQUIRED = {"id", "kind", "symbol", "timeframe", "direction", "formed_at", "detected_at",
            "levels", "status", "invalidation", "explanation", "params", "disclaimer"}


def wave_bars(n=400) -> dict[datetime, Candle]:
    """Deterministic swinging market so structure, zones and sweeps appear."""
    now = datetime.now(UTC)
    start = now - timedelta(minutes=15 * n)
    start = start.replace(minute=start.minute - start.minute % 15, second=0, microsecond=0)
    out, prev = {}, Decimal(100)
    for i in range(n + 2):
        ts = start + i * timedelta(minutes=15)
        mid = 100 + 8 * math.sin(i / 7) + 3 * math.sin(i / 2.3) + i * 0.02
        close = Decimal(f"{mid:.2f}")
        hi = max(prev, close) + Decimal("0.6")
        lo = min(prev, close) - Decimal("0.6")
        vol = Decimal(900 if i % 37 == 0 else 100 + i % 5)
        out[ts] = Candle(ts=ts, open=prev, high=hi, low=lo, close=close, volume=vol)
        prev = close
    return out


async def _clean(app):
    async with app.state.sessionmaker() as db:
        await db.execute(text("TRUNCATE detections"))
        await db.commit()


async def test_analysis_returns_explained_detections_and_records_them(make_client):  # noqa: F811
    cb = StubProvider(COINBASE, [Timeframe.M15], wave_bars())
    client, app = await make_client({"coinbase": cb})
    await _clean(app)
    r = await client.get("/api/analysis", params={
        "symbol": "BTC/USD", "tf": "15m", "limit": 400, "indicators": "sma:20,rsi,macd"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "analysis" and body["disclaimer"].startswith("Pattern detection")
    assert body["provenance"]["source"] == "coinbase"
    assert any("unfinished bar" in n for n in body["notes"])
    dets = body["detections"]
    assert dets and {d["kind"] for d in dets} >= {"fair_value_gap", "break_of_structure"}
    for d in dets:
        assert REQUIRED <= d.keys()
        assert d["symbol"] == "BTC/USD" and d["timeframe"] == "15m"
        assert d["invalidation"] and d["explanation"]
        assert d["window_dependent"] is (d["kind"] in ("support_resistance",
                                                       "fibonacci_retracement"))
        # nothing is derived from the still-forming bar
        assert datetime.fromisoformat(d["detected_at"]) <= datetime.fromisoformat(
            body["last_closed_bar"]) + timedelta(minutes=15)
    assert set(body["indicators"]) == {"sma:20", "rsi:14", "macd"}
    assert set(body["indicators"]["macd"]) == {"macd", "signal", "histogram"}
    sma = body["indicators"]["sma:20"]["value"]
    assert len(sma) == body["bars_used"] - 19 and all(p["v"] is not None for p in sma)
    assert body["recorded"] == len(dets)

    hist = (await client.get("/api/detections", params={"symbol": "BTC/USD"})).json()
    assert hist["detections"] and hist["disclaimer"]
    first = {h["id"]: h["first_seen_at"] for h in hist["detections"]}

    # Re-running does not duplicate and keeps the first sighting.
    await client.get("/api/analysis", params={"symbol": "BTC/USD", "tf": "15m", "limit": 400})
    async with app.state.sessionmaker() as db:
        n = await db.scalar(text("SELECT count(*) FROM detections"))
    assert n == len(dets)
    again = (await client.get("/api/detections", params={"symbol": "BTC/USD"})).json()
    for h in again["detections"]:
        assert h["first_seen_at"] == first[h["id"]]
        assert h["last_seen_at"] >= h["first_seen_at"]


async def test_analysis_is_deterministic(make_client):  # noqa: F811
    cb = StubProvider(COINBASE, [Timeframe.M15], wave_bars())
    client, app = await make_client({"coinbase": cb})
    await _clean(app)
    p = {"symbol": "BTC/USD", "tf": "15m", "limit": 300}
    a = (await client.get("/api/analysis", params=p)).json()
    b = (await client.get("/api/analysis", params=p)).json()
    assert a["detections"] == b["detections"]


async def test_module_filter_and_validation(make_client):  # noqa: F811
    cb = StubProvider(COINBASE, [Timeframe.M15], wave_bars())
    client, app = await make_client({"coinbase": cb})
    await _clean(app)
    r = (await client.get("/api/analysis", params={
        "symbol": "BTC/USD", "tf": "15m", "modules": "fvg"})).json()
    assert r["modules"] == ["fvg"] and {d["kind"] for d in r["detections"]} == {"fair_value_gap"}
    assert (await client.get("/api/analysis", params={
        "symbol": "BTC/USD", "modules": "astrology"})).status_code == 422
    assert (await client.get("/api/analysis", params={
        "symbol": "BTC/USD", "indicators": "sma:0"})).status_code == 422
    assert (await client.get("/api/analysis", params={"symbol": "NOPE"})).status_code == 404


async def test_unavailable_instrument_has_no_detections(make_client):  # noqa: F811
    client, app = await make_client({})
    r = (await client.get("/api/analysis", params={"symbol": "CL1!", "tf": "1D"})).json()
    assert r["kind"] == "unavailable" and r["detections"] == [] and r["reason"]


async def test_analysis_requires_login(make_client):  # noqa: F811
    client, _ = await make_client({})
    await client.post("/api/auth/logout")
    assert (await client.get("/api/analysis", params={"symbol": "BTC/USD"})).status_code == 401
    assert (await client.get("/api/detections")).status_code == 401
