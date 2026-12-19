"""Alpaca News API (free with an Alpaca data key): Benzinga headlines tagged with tickers.

Built to the published Market Data API reference (GET /v1beta1/news). We store the headline,
the short summary and the link; full article content is never requested or republished.
"""

from __future__ import annotations

from datetime import datetime

import httpx

from app.marketdata.adapters._util import iso, parse_rfc3339
from app.marketdata.http import ProviderError, ProviderHTTP
from app.marketdata.resilience import TokenBucket
from app.news.base import NewsProvider, NewsRecord, clean_text

PAGE = 50
MAX_PAGES = 4


class AlpacaNews(NewsProvider):
    id = "alpaca"
    name = "Alpaca News (Benzinga)"
    terms_note = "Headlines and summaries link to the publisher; full content is not stored."

    def __init__(self, key_id: str, secret_key: str, *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.http = ProviderHTTP("alpaca-news", "https://data.alpaca.markets", transport=transport,
                                 headers={"APCA-API-KEY-ID": key_id,
                                          "APCA-API-SECRET-KEY": secret_key},
                                 limiter=TokenBucket.per_minute(60))

    @staticmethod
    def parse(item: dict) -> NewsRecord | None:
        if not item.get("id") or not item.get("headline") or not item.get("url"):
            return None
        return NewsRecord(
            source="alpaca", external_id=str(item["id"]),
            published_at=parse_rfc3339("alpaca-news", item.get("created_at") or item["updated_at"]),
            headline=clean_text(item["headline"], 400) or "", url=str(item["url"]),
            summary=clean_text(item.get("summary")), author=clean_text(item.get("author"), 200),
            publisher=item.get("source") or None,
            symbols=tuple(str(s).upper() for s in item.get("symbols") or []),
            categories=("company",))

    async def fetch(self, since: datetime | None) -> list[NewsRecord]:
        params: dict[str, object] = {"limit": PAGE, "sort": "desc", "include_content": "false",
                                     "exclude_contentless": "false"}
        if since is not None:
            params["start"] = iso(since)
        out: list[NewsRecord] = []
        for _ in range(MAX_PAGES):
            payload = await self.http.get_json("/v1beta1/news", params)
            if not isinstance(payload, dict) or not isinstance(payload.get("news"), list):
                raise ProviderError("alpaca-news", "unexpected news payload")
            out += [r for r in map(self.parse, payload["news"]) if r is not None]
            token = payload.get("next_page_token")
            if not token or since is None:  # first poll: one page of the latest is enough
                break
            params["page_token"] = token
        return out

    async def aclose(self) -> None:
        await self.http.aclose()
