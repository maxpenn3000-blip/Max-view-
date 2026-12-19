"""News adapters: parsing, cleaning, dedupe ids and failure handling (no network)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from app.marketdata.http import ProviderError
from app.news.alpaca import AlpacaNews
from app.news.base import NewsRecord, clean_text
from app.news.rss import FEEDS, RssNews, parse_feed
from app.services.news import symbol_map, to_row

RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Fed</title>
<item><title>Federal Reserve issues FOMC statement</title>
<link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261216a.htm</link>
<guid isPermaLink="true">https://www.federalreserve.gov/newsevents/pressreleases/monetary20261216a.htm</guid>
<description>&lt;p&gt;The Committee  decided&lt;/p&gt; to maintain the target range.</description>
<category>Monetary Policy</category>
<pubDate>Wed, 16 Dec 2026 19:00:00 GMT</pubDate></item>
<item><title>No date</title><link>https://www.federalreserve.gov/x.htm</link></item>
<item><title>Bad link</title><link>javascript:alert(1)</link>
<pubDate>Wed, 16 Dec 2026 19:00:00 GMT</pubDate></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Natural gas storage report</title>
<link href="https://www.eia.gov/todayinenergy/detail.php?id=1"/>
<id>tag:eia.gov,2026:1</id><updated>2026-12-17T15:30:00Z</updated>
<summary>Working gas fell.</summary></entry>
</feed>"""


def test_rss_items_parse_and_unusable_items_are_skipped():
    items = parse_feed(FEEDS["fed_press"], RSS)
    assert len(items) == 1  # no date / non-http link are skipped, never back-filled
    it = items[0]
    assert it.source == "rss:fed_press"
    assert it.published_at == datetime(2026, 12, 16, 19, tzinfo=UTC)
    assert it.summary == "The Committee decided to maintain the target range."
    assert it.categories == ("macro", "central_bank", "monetary policy")
    assert it.symbols == ()  # official releases carry no invented ticker tags


def test_atom_entries_parse():
    [it] = parse_feed(FEEDS["eia_today"], ATOM)
    assert it.external_id == "tag:eia.gov,2026:1"
    assert it.published_at == datetime(2026, 12, 17, 15, 30, tzinfo=UTC)
    assert it.url.startswith("https://www.eia.gov/")


def test_invalid_or_hostile_xml_is_a_provider_error():
    with pytest.raises(ProviderError):
        parse_feed(FEEDS["fed_press"], "<rss><channel><item>")
    bomb = ('<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa">'
            '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><rss><channel><item>'
            '<title>&b;</title></item></channel></rss>')
    with pytest.raises(ProviderError):
        parse_feed(FEEDS["fed_press"], bomb)


def test_clean_text_and_stable_ids():
    assert clean_text("<b>A&amp;B</b>\n\n  c") == "A&B c"
    assert clean_text("   ") is None
    assert len(clean_text("x" * 1000) or "") == 600
    a = NewsRecord("alpaca", "1", datetime(2026, 1, 1, tzinfo=UTC), "h", "https://x")
    b = NewsRecord("alpaca", "1", datetime(2026, 1, 2, tzinfo=UTC), "h2", "https://y")
    c = NewsRecord("rss:fed_press", "1", datetime(2026, 1, 1, tzinfo=UTC), "h", "https://x")
    assert a.id == b.id != c.id


async def test_alpaca_news_request_and_parse():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"news": [
            {"id": 24803233, "headline": "Apple shares rise", "author": "Benzinga Newsdesk",
             "created_at": "2026-12-18T11:08:42Z", "updated_at": "2026-12-18T11:08:43Z",
             "summary": "<p>Summary</p>", "content": "", "url": "https://www.benzinga.com/a",
             "symbols": ["AAPL", "BTCUSD"], "source": "benzinga"},
            {"id": 2, "headline": "", "url": "https://x"},  # unusable: no headline
        ], "next_page_token": None})

    p = AlpacaNews("KEYID", "SECRET", transport=httpx.MockTransport(handler))
    [it] = await p.fetch(datetime(2026, 12, 18, tzinfo=UTC))
    assert seen[0].url.path == "/v1beta1/news"
    assert seen[0].url.params["start"] == "2026-12-18T00:00:00Z"
    assert seen[0].url.params["include_content"] == "false"
    assert seen[0].headers["APCA-API-KEY-ID"] == "KEYID"
    assert (it.external_id, it.publisher, it.summary) == ("24803233", "benzinga", "Summary")
    assert it.symbols == ("AAPL", "BTCUSD")


async def test_news_http_errors_do_not_leak_credentials():
    leak = httpx.MockTransport(lambda r: httpx.Response(403, text="SECRET-NEWS-KEY"))
    p = AlpacaNews("KEYID", "SECRET-NEWS-KEY", transport=leak)
    with pytest.raises(ProviderError) as e:
        await p.fetch(None)
    assert "SECRET" not in str(e.value) and "403" in str(e.value)


async def test_rss_fetch_filters_by_since_and_sends_a_generic_agent():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text=RSS)

    p = RssNews(FEEDS["fed_press"], transport=httpx.MockTransport(handler))
    assert len(await p.fetch(None)) == 1
    assert await p.fetch(datetime(2026, 12, 17, tzinfo=UTC)) == []
    assert seen[0].url.path == "/feeds/press_all.xml"
    assert seen[0].headers["User-Agent"].startswith("TraderView/")


def test_tickers_map_to_instruments_and_unknown_ones_are_kept():
    ps = lambda p, s: SimpleNamespace(provider=p, provider_symbol=s)  # noqa: E731
    insts = [SimpleNamespace(symbol="BTC/USD", provider_symbols=[ps("coinbase", "BTC-USD")]),
             SimpleNamespace(symbol="BRK.B", provider_symbols=[ps("alpaca", "BRK.B")])]
    smap = symbol_map(insts)  # type: ignore[arg-type]
    rec = NewsRecord("alpaca", "1", datetime(2026, 1, 1, tzinfo=UTC), "h", "https://x",
                     symbols=("BTCUSD", "BRK.B", "TSM"))
    row = to_row(rec, smap)
    assert row["symbols"] == ["BTC/USD", "BRK.B", "TSM"]
    assert json.dumps(row, default=str)
