"""News poller + API against the real database and Redis, with fake sources (no network)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from app.marketdata.http import ProviderError
from app.news.base import NewsProvider, NewsRecord
from app.services.news import KEY_NEWS_STATUS, NewsPoller

from .test_candles import make_client  # noqa: F401

T0 = datetime(2026, 12, 18, 12, tzinfo=UTC)


class FakeSource(NewsProvider):
    id, name, terms_note = "alpaca", "Fake Alpaca", ""

    def __init__(self) -> None:
        self.calls: list[datetime | None] = []

    async def fetch(self, since):  # type: ignore[no-untyped-def]
        self.calls.append(since)
        recs = [NewsRecord("alpaca", str(i), T0 - timedelta(hours=i), f"Headline {i}",
                           f"https://example.com/{i}", summary="s 100% sure",
                           symbols=("BTCUSD",) if i % 2 else ("AAPL",), categories=("company",))
                for i in range(5)]
        return [r for r in recs if since is None or r.published_at >= since]


class BrokenSource(NewsProvider):
    id, name, terms_note = "rss:fed_press", "Fed", ""

    async def fetch(self, since):  # type: ignore[no-untyped-def]
        raise ProviderError("rss:fed_press", "HTTP 503")


async def test_poll_dedupes_maps_symbols_and_reports_failures(make_client):  # noqa: F811
    client, app = await make_client({})
    src = FakeSource()
    poller = NewsPoller(app.state.sessionmaker, app.state.redis, [src, BrokenSource()])
    first = await poller.poll_once()
    assert first[0]["inserted"] == 5
    assert (first[1]["ok"], first[1]["error"]) == (False, "rss:fed_press: HTTP 503")
    second = await poller.poll_once()
    assert src.calls[1] == T0  # resumes from the newest stored item
    assert second[0]["fetched"] == 1 and second[0]["inserted"] == 0  # duplicate ignored

    body = (await client.get("/api/news")).json()
    assert [i["headline"] for i in body["items"]] == [f"Headline {i}" for i in range(5)]
    btc = (await client.get("/api/news", params={"symbol": "BTC/USD"})).json()["items"]
    assert {i["headline"] for i in btc} == {"Headline 1", "Headline 3"}
    assert len((await client.get("/api/news", params={"q": "100%"})).json()["items"]) == 5
    assert (await client.get("/api/news", params={"q": "nothing"})).json()["items"] == []
    page = (await client.get("/api/news", params={"limit": 2})).json()
    assert page["next_before"] is not None
    rest = (await client.get("/api/news", params={"before": page["next_before"]})).json()["items"]
    assert [i["headline"] for i in rest] == ["Headline 2", "Headline 3", "Headline 4"]
    naive = await client.get("/api/news", params={"before": "2026-12-18T00:00:00"})
    assert naive.status_code == 422

    status = await app.state.redis.hgetall(KEY_NEWS_STATUS)
    assert json.loads(status["rss:fed_press"])["ok"] is False
    srcs = {s["id"]: s for s in (await client.get("/api/news/sources")).json()["sources"]}
    assert srcs["alpaca"]["enabled"] is False and "TV_ALPACA_KEY_ID" in srcs["alpaca"]["reason"]
    assert srcs["rss:fed_press"]["last_poll"]["error"] == "rss:fed_press: HTTP 503"
    assert (await client.post("/api/news/refresh")).status_code == 202
