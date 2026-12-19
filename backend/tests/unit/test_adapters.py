import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.domain import FeedClass, Timeframe
from app.marketdata.adapters.alpaca import AlpacaProvider
from app.marketdata.adapters.coinbase import CoinbaseProvider
from app.marketdata.adapters.fred import FredProvider
from app.marketdata.adapters.kraken import KrakenProvider
from app.marketdata.adapters.oanda import OandaProvider
from app.marketdata.http import ProviderError

REC = Path(__file__).resolve().parents[1] / "fixtures" / "recorded"
NOW = datetime(2026, 12, 18, tzinfo=UTC)


def load(name):
    return json.loads((REC / name).read_text())


# --- Coinbase & Kraken: parsers against REAL recorded responses -----------------------

def test_coinbase_parses_real_candles():
    rows = load("coinbase_btcusd_15m.json")
    candles = CoinbaseProvider().parse_candles(rows, Timeframe.M15, NOW)
    assert len(candles) == len(rows) > 100
    assert all(a.ts < b.ts for a, b in zip(candles, candles[1:], strict=False))  # sorted
    assert all(c.ts.minute % 15 == 0 for c in candles)
    assert all(c.low <= min(c.open, c.close) and c.high >= max(c.open, c.close) for c in candles)


def test_coinbase_parses_real_ticker():
    q = CoinbaseProvider().parse_ticker("BTC-USD", load("coinbase_btcusd_ticker.json"))
    assert q.bid <= q.ask and q.last and q.provenance.feed_class is FeedClass.REALTIME
    assert q.provenance.as_of.tzinfo is not None


def test_kraken_parses_real_ohlc_and_marks_current_bar_incomplete():
    payload = load("kraken_xbtusd_15m.json")
    recorded = max(r[0] for r in next(v for k, v in payload["result"].items() if k != "last"))
    now = datetime.fromtimestamp(recorded, UTC) + timedelta(minutes=5)
    candles = KrakenProvider().parse_ohlc(payload, Timeframe.M15, now)
    assert 700 <= len(candles) <= 721
    assert not candles[-1].complete and all(c.complete for c in candles[:-1])


def test_kraken_parses_real_ticker():
    q = KrakenProvider().parse_ticker("BTC/USD", load("kraken_xbtusd_ticker.json"), NOW)
    assert q.bid <= q.ask and q.last
    assert "time of receipt" in q.provenance.note


def test_kraken_api_error_is_surfaced():
    with pytest.raises(ProviderError, match="EQuery"):
        KrakenProvider().parse_ohlc({"error": ["EQuery:Unknown asset pair"]}, Timeframe.H1, NOW)


# --- HTTP behaviour --------------------------------------------------------------------

async def test_coinbase_paginates_in_300_bar_chunks():
    calls = []

    def handler(req: httpx.Request):
        calls.append(dict(req.url.params))
        return httpx.Response(200, json=[])

    p = CoinbaseProvider(transport=httpx.MockTransport(handler))
    start = datetime(2026, 12, 1, tzinfo=UTC)
    await p.get_candles("BTC-USD", Timeframe.M15, start, start + timedelta(minutes=15 * 650))
    assert len(calls) == 3 and calls[0]["granularity"] == "900"
    await p.aclose()


async def test_retries_on_429_then_succeeds():
    attempts = []

    def handler(req):
        attempts.append(1)
        if len(attempts) < 3:
            return httpx.Response(429, headers={"retry-after": "0"})
        return httpx.Response(200, json=load("coinbase_btcusd_ticker.json"))

    p = CoinbaseProvider(transport=httpx.MockTransport(handler))
    p.http.base_delay = 0.001
    assert (await p.get_quote("BTC-USD")).last
    assert len(attempts) == 3
    await p.aclose()


async def test_errors_never_leak_credentials():
    def handler(req):
        return httpx.Response(401, text=f"bad key {req.url.params.get('api_key')}")

    p = FredProvider("SECRET-FRED-KEY-123", transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError) as exc:
        await p.get_line_series("SP500", Timeframe.D1, NOW - timedelta(days=5), NOW)
    assert "SECRET" not in str(exc.value) and exc.value.status == 401
    await p.aclose()


async def test_network_failure_becomes_provider_error():
    def handler(req):
        raise httpx.ConnectError("boom")

    p = KrakenProvider(transport=httpx.MockTransport(handler))
    p.http.base_delay = 0.001
    with pytest.raises(ProviderError, match="network error"):
        await p.get_quote("BTC/USD")
    await p.aclose()


# --- OANDA / Alpaca / FRED: doc-shaped payloads (see fixtures/doc_shaped/README.md) ----

async def test_oanda_requests_utc_aligned_mid_candles():
    seen = {}

    def handler(req):
        seen.update(req.url.params)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"instrument": "EUR_USD", "granularity": "H4", "candles": [
            {"complete": True, "volume": 1234, "time": "2026-12-15T00:00:00.000000000Z",
             "mid": {"o": "1.05010", "h": "1.05230", "l": "1.04950", "c": "1.05200"}},
            {"complete": False, "volume": 87, "time": "2026-12-15T04:00:00.000000000Z",
             "mid": {"o": "1.05200", "h": "1.05260", "l": "1.05150", "c": "1.05240"}}]})

    p = OandaProvider("tok", "001-001-1-001", transport=httpx.MockTransport(handler))
    s = await p.get_candles("EUR_USD", Timeframe.H4, NOW - timedelta(days=3), NOW)
    assert seen["alignmentTimezone"] == "UTC" and seen["dailyAlignment"] == "0"
    assert seen["price"] == "M" and seen["auth"] == "Bearer tok"
    assert [c.complete for c in s.candles] == [True, False]
    assert "tick count" in s.provenance.note
    await p.aclose()


def test_oanda_pricing_bid_ask_no_last():
    q = OandaProvider("t", "a").parse_pricing("EUR_USD", {"prices": [{
        "instrument": "EUR_USD", "time": "2026-12-15T10:00:00.123456789Z", "tradeable": True,
        "bids": [{"price": "1.05200", "liquidity": 1000000}],
        "asks": [{"price": "1.05212", "liquidity": 1000000}]}]})
    assert q.bid < q.ask and q.last is None  # spot FX has no "last trade"


async def test_alpaca_follows_pages_and_labels_iex():
    pages = [{"bars": [{"t": "2026-12-15T14:30:00Z", "o": 250.1, "h": 251, "l": 249.8,
                        "c": 250.7, "v": 18234, "n": 210, "vw": 250.4}],
              "symbol": "AAPL", "next_page_token": "abc"},
             {"bars": [{"t": "2026-12-15T14:45:00Z", "o": 250.7, "h": 250.9, "l": 250.2,
                        "c": 250.3, "v": 9120, "n": 120, "vw": 250.5}],
              "symbol": "AAPL", "next_page_token": None}]
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        assert req.headers["apca-api-key-id"] == "kid"
        return httpx.Response(200, json=pages[len(seen) - 1])

    p = AlpacaProvider("kid", "sec", transport=httpx.MockTransport(handler))
    s = await p.get_candles("AAPL", Timeframe.M15, NOW - timedelta(days=5), NOW)
    assert len(s.candles) == 2 and seen[0]["feed"] == "iex" and seen[1]["page_token"] == "abc"
    assert "IEX" in s.provenance.note
    await p.aclose()


def test_fred_skips_missing_values_instead_of_filling():
    pts = FredProvider("k").parse_observations({"observations": [
        {"date": "2026-12-11", "value": "6801.2"}, {"date": "2026-12-12", "value": "."},
        {"date": "2026-12-15", "value": "6822.9"}]})
    assert [p.ts.day for p in pts] == [11, 15]


# --------------------------------------------------------------------- WS streams (recorded)
def _rec(name):
    import json
    from decimal import Decimal
    from pathlib import Path
    p = Path(__file__).resolve().parents[1] / "fixtures" / "recorded" / name
    return json.loads(p.read_text(), parse_float=Decimal)


def test_coinbase_ws_ticker_from_recorded_messages():
    from app.marketdata.adapters.coinbase import CoinbaseProvider

    msgs = _rec("coinbase_ws_ticker.json")
    p = CoinbaseProvider()
    quotes = [q for m in msgs if (q := p.parse_ws(m))]
    assert len(quotes) == 3  # the subscriptions ack yields nothing
    q = quotes[0]
    assert q.symbol == "BTC-USD" and str(q.last) == msgs[1]["price"]
    assert str(q.bid) == msgs[1]["best_bid"] and str(q.ask) == msgs[1]["best_ask"]
    assert q.provenance.feed_class == "realtime" and q.provenance.as_of.year == 2026


def test_kraken_ws_ticker_from_recorded_messages():
    from app.marketdata.adapters.kraken import KrakenProvider

    msgs = _rec("kraken_ws_ticker.json")
    p = KrakenProvider()
    quotes = [q for m in msgs for q in p.parse_ws(m)]
    assert len(quotes) == 1  # status, ack and heartbeats yield nothing
    q = quotes[0]
    snap = next(m for m in msgs if m.get("type") == "snapshot")["data"][0]
    assert q.symbol == "BTC/USD" and q.last == snap["last"] and q.bid <= q.ask
    assert q.provenance.as_of.isoformat().startswith("2026-12-17T18:02:57")


def test_stream_errors_raise_instead_of_being_ignored():
    import pytest

    from app.marketdata.adapters.coinbase import CoinbaseProvider
    from app.marketdata.adapters.kraken import KrakenProvider
    from app.marketdata.http import ProviderError

    with pytest.raises(ProviderError):
        CoinbaseProvider().parse_ws({"type": "error", "message": "bad product"})
    with pytest.raises(ProviderError):
        KrakenProvider().parse_ws({"method": "subscribe", "success": False, "error": "x"})


async def test_coinbase_never_requests_a_chunk_starting_in_the_future():
    """Regression: the live tail asks up to now + one bar; a 300-bar chunk boundary falling after
    now produced a chunk starting in the future, which Coinbase rejects with HTTP 400."""
    calls = []

    def handler(req: httpx.Request):
        calls.append(dict(req.url.params))
        return httpx.Response(200, json=[])

    p = CoinbaseProvider(transport=httpx.MockTransport(handler))
    now = datetime.now(UTC)
    start = now - timedelta(minutes=15 * 300) + timedelta(minutes=5)  # boundary lands at now+5m
    await p.get_candles("BTC-USD", Timeframe.M15, start, now + timedelta(minutes=15))
    assert len(calls) == 1
    assert all(datetime.fromisoformat(c["start"].replace("Z", "+00:00")) < now for c in calls)
    await p.aclose()
