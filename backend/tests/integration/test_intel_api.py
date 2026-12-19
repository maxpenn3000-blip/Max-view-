"""Scanner snapshots, relationship statistics and confirmation against real Postgres/Redis,
with a deterministic stub source (a sine wave shared by every crypto pair)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.domain import Candle, CandleSeries, FeedClass, Provenance, Timeframe
from app.marketdata.adapters.descriptors import COINBASE
from app.marketdata.base import MarketDataProvider
from app.services.scanner import KEY_SNAPSHOTS, Scanner

from .test_candles import make_client  # noqa: F401

PERIOD = 200  # bars per sine cycle
SCALE = {"BTC-USD": 40000, "ETH-USD": 2000, "SOL-USD": 150, "XRP-USD": 2, "LTC-USD": 90}


def price(sym: str, ts: datetime, tf: Timeframe) -> Decimal:
    i = int(ts.timestamp()) // int(tf.duration.total_seconds())
    return Decimal(f"{SCALE[sym] * (1 + 0.1 * math.sin(2 * math.pi * i / PERIOD)):.4f}")


class WaveProvider(MarketDataProvider):
    def __init__(self):
        self.descriptor = COINBASE
        self.native_timeframes = frozenset({Timeframe.M15, Timeframe.H1, Timeframe.D1})
        self.history_limit_bars = None

    async def get_candles(self, provider_symbol, timeframe, start, end):
        now = datetime.now(UTC)
        step = timeframe.duration
        t = datetime.fromtimestamp((int(start.timestamp()) // int(step.total_seconds()) + 1)
                                   * int(step.total_seconds()), UTC)
        out = []
        while t < min(end, now):
            o, c = price(provider_symbol, t, timeframe), price(provider_symbol, t + step, timeframe)
            out.append(Candle(ts=t, open=o, close=c, high=max(o, c) * Decimal("1.001"),
                              low=min(o, c) * Decimal("0.999"), volume=Decimal(100),
                              complete=t + step <= now))
            t += step
        return CandleSeries(symbol=provider_symbol, timeframe=timeframe, candles=out,
                            provenance=Provenance(source="coinbase", feed_class=FeedClass.REALTIME,
                                                  as_of=now))


def phase_time(phase: int) -> datetime:
    """A recent 15m bar time whose index is `phase` mod PERIOD (0 = steepest rise)."""
    step = 900
    now_i = int(datetime.now(UTC).timestamp()) // step
    i = next(i for i in range(now_i - 120, 0, -1) if i % PERIOD == phase)
    return datetime.fromtimestamp(i * step, UTC)


async def _clean(app):
    async with app.state.sessionmaker() as db:
        await db.execute(text("TRUNCATE confirmation_runs, detections"))
        await db.commit()
    await app.state.redis.delete(KEY_SNAPSHOTS)


async def test_scanner_snapshots_cover_every_instrument(make_client):  # noqa: F811
    client, app = await make_client({"coinbase": WaveProvider()})
    await _clean(app)
    scanner = Scanner(app.state.sessionmaker, app.state.redis, app.state.candles)
    meta = await scanner.run_once()
    assert meta["scanned"] == 5 and meta["ok"] == 5 and meta["errors"] == 0
    body = (await client.get("/api/snapshots")).json()
    rows = {r["symbol"]: r for r in body["rows"]}
    assert len(rows) == 66 and body["meta"]["scanned"] == 5
    btc = rows["BTC/USD"]
    assert btc["status"] == "ok" and btc["provenance"]["source"] == "coinbase"
    m = btc["metrics"]
    for k in ("last", "chg_1d", "chg_1w", "chg_1m", "rsi14", "atr_pct", "dist_sma50", "rvol"):
        assert m[k] is not None, k
    assert m["bars"] >= 200
    assert isinstance(btc["recent"], list)
    assert all(r["timeframe"] in ("15m", "30m", "4h") for r in btc["recent"])
    # instruments without a source are listed honestly, with no numbers
    assert rows["EUR/USD"]["status"] == "no_source" and "metrics" not in rows["EUR/USD"]
    assert rows["CL1!"]["status"] == "no_source"
    # scanner records the detections it reports
    async with app.state.sessionmaker() as db:
        assert await db.scalar(text("SELECT count(*) FROM detections")) > 0


async def test_relationships_report_measured_statistics(make_client):  # noqa: F811
    client, app = await make_client({"coinbase": WaveProvider()})
    params = {"symbol": "BTC/USD", "tf": "15m"}
    body = (await client.get("/api/relationships", params=params)).json()
    rel = {r["symbol"]: r for r in body["relationships"]}
    assert rel["ETH/USD"]["state"] == "holding"
    assert rel["ETH/USD"]["stats"]["correlation"] > 0.9 and rel["ETH/USD"]["stats"]["n"] >= 40
    assert rel["QQQ"]["state"] == "missing_data" and rel["QQQ"]["note"]
    assert body["graph_version"] and body["disclaimer"]


async def test_confirmation_agrees_and_disagrees_on_real_rules(make_client):  # noqa: F811
    client, app = await make_client({"coinbase": WaveProvider()})
    await _clean(app)
    rising = phase_time(0) + timedelta(minutes=15)  # just after the steepest rise
    p = {"symbol": "BTC/USD", "tf": "15m", "as_of": rising.isoformat()}
    up = (await client.get("/api/confirmation", params={**p, "direction": "bullish"})).json()
    assert up["state"] == "agree", up["summary"]
    counted = [e for e in up["evidence"] if e["counted"]]
    assert {e["symbol"] for e in counted} >= {"ETH/USD", "SOL/USD"}
    assert all(e["stats"]["n"] >= 40 for e in counted)
    qqq = next(e for e in up["evidence"] if e["symbol"] == "QQQ")
    assert qqq["state"] == "missing_data" and not qqq["counted"]
    assert any("QQQ" in lim for lim in up["limitations"])
    down = (await client.get("/api/confirmation", params={**p, "direction": "bearish"})).json()
    assert down["state"] == "disagree"
    # every run is audited with its evidence
    runs = (await client.get("/api/confirmations")).json()["runs"]
    assert [r["state"] for r in runs[:2]] == ["disagree", "agree"]
    assert runs[0]["evidence"] and runs[0]["engine_version"] and runs[0]["graph_version"]


async def test_confirmation_of_a_recorded_detection(make_client):  # noqa: F811
    client, app = await make_client({"coinbase": WaveProvider()})
    await _clean(app)
    from app.services.detections import record_detections
    from app.ta.model import Detection, Direction, Kind, Status

    at = phase_time(0) + timedelta(minutes=15)
    det = Detection(id="break_of_structure:BTC/USD:15m:test:bullish", kind=Kind.BOS,
                    symbol="BTC/USD", timeframe="15m", direction=Direction.BULLISH,
                    formed_at=at - timedelta(hours=5), detected_at=at, bar_range=(at, at),
                    levels={"broken_level": Decimal(1)}, status=Status.CONFIRMED,
                    invalidation="test", explanation="test", params={})
    async with app.state.sessionmaker() as db:
        inst_id = await db.scalar(text("SELECT id FROM instruments WHERE symbol='BTC/USD'"))
    await record_detections(app.state.sessionmaker, inst_id, [det], source="coinbase",
                            feed_class="realtime")
    r = (await client.get("/api/confirmation", params={"detection_id": det.id})).json()
    assert r["detection_id"] == det.id and r["as_of"] == at.isoformat()
    assert r["state"] == "agree" and r["direction"] == "bullish"
    missing = await client.get("/api/confirmation", params={"detection_id": "nope"})
    assert missing.status_code == 404
    assert (await client.get("/api/confirmation", params={"symbol": "BTC/USD"})).status_code == 422


async def test_confirmation_without_related_data_is_missing_data(make_client):  # noqa: F811
    client, app = await make_client({})
    r = (await client.get("/api/confirmation", params={
        "symbol": "EUR/USD", "tf": "1h", "direction": "bullish"})).json()
    assert r["state"] == "missing_data"
    assert all(not e["counted"] for e in r["evidence"])
