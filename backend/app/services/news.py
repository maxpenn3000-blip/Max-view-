"""News polling: fetch from each configured source, map tickers to instruments, store deduplicated.

A source failing is recorded in its status and never stops the others. Nothing is summarised,
scored or rewritten: items are stored as the source published them (headline, summary, link).
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.marketdata.base import AdapterStatus
from app.marketdata.http import ProviderError
from app.marketdata.registry import ProviderRegistry
from app.news.alpaca import AlpacaNews
from app.news.base import NewsProvider, NewsRecord
from app.news.rss import FEEDS, RssNews
from app.persistence.models import Instrument, NewsItem
from app.realtime import CHANNEL_EVENTS

log = logging.getLogger("traderview.news")
KEY_NEWS_STATUS = "tv:news:status"


@dataclass(frozen=True)
class SourceInfo:
    id: str
    name: str
    kind: str  # "api" | "rss"
    enabled: bool
    reason: str | None
    url: str | None = None


def news_sources(settings: Settings, registry: ProviderRegistry) -> list[SourceInfo]:
    """Which news sources this configuration would poll, and why the others are off."""
    out = []
    alp = registry.get("alpaca") if "alpaca" in registry else None
    ready = alp is not None and alp.status is AdapterStatus.READY
    out.append(SourceInfo("alpaca", AlpacaNews.name, "api", ready,
                          None if ready else "Needs TV_ALPACA_KEY_ID and TV_ALPACA_SECRET_KEY"))
    wanted = {f.strip() for f in settings.news_feeds.split(",") if f.strip()}
    for f in FEEDS.values():
        on = f.id in wanted
        out.append(SourceInfo(f"rss:{f.id}", f.name, "rss", on,
                              None if on else "Not listed in TV_NEWS_FEEDS", f.url))
    return out


def build_news_providers(settings: Settings, registry: ProviderRegistry) -> list[NewsProvider]:
    out: list[NewsProvider] = []
    for s in news_sources(settings, registry):
        if not s.enabled:
            continue
        if s.id == "alpaca":
            out.append(AlpacaNews(settings.alpaca_key_id.get_secret_value(),
                                  settings.alpaca_secret_key.get_secret_value()))
        else:
            out.append(RssNews(FEEDS[s.id.removeprefix("rss:")]))
    return out


def symbol_map(instruments: list[Instrument]) -> dict[str, str]:
    """Raw source ticker -> our instrument symbol (BTCUSD -> BTC/USD, AAPL -> AAPL)."""
    m: dict[str, str] = {}
    for i in instruments:
        m[i.symbol.upper()] = i.symbol
        m[i.symbol.replace("/", "").upper()] = i.symbol
        for ps in i.provider_symbols or []:
            if ps.provider == "alpaca":
                m[ps.provider_symbol.upper()] = i.symbol
    return m


def to_row(r: NewsRecord, smap: dict[str, str]) -> dict[str, Any]:
    # Tickers we list are stored as our symbols; others are kept as the source wrote them.
    symbols = list(dict.fromkeys(smap.get(s, s) for s in r.symbols))
    return {"id": r.id, "source": r.source, "external_id": r.external_id,
            "published_at": r.published_at, "headline": r.headline, "summary": r.summary,
            "url": r.url, "author": r.author, "publisher": r.publisher, "symbols": symbols,
            "categories": list(r.categories)}


class NewsPoller:
    def __init__(self, sm: async_sessionmaker[AsyncSession], redis: Redis,
                 providers: list[NewsProvider], interval: float = 300.0) -> None:
        self.sm, self.redis, self.providers, self.interval = sm, redis, providers, interval
        self.trigger = asyncio.Event()

    async def _latest(self, db: AsyncSession, source: str) -> datetime | None:
        return await db.scalar(select(func.max(NewsItem.published_at))
                               .where(NewsItem.source == source))

    async def poll_one(self, p: NewsProvider, smap: dict[str, str]) -> dict[str, Any]:
        status: dict[str, Any] = {"source": p.id, "name": p.name,
                                  "polled_at": datetime.now(UTC).isoformat()}
        try:
            async with self.sm() as db:
                since = await self._latest(db, p.id)
            recs = await p.fetch(since)
        except ProviderError as exc:
            return {**status, "ok": False, "error": str(exc), "fetched": 0, "inserted": 0}
        rows = [to_row(r, smap) for r in recs if r.headline]
        inserted = 0
        if rows:
            async with self.sm() as db:
                res = await db.execute(insert(NewsItem).values(rows)
                                       .on_conflict_do_nothing(index_elements=["id"])
                                       .returning(NewsItem.id))
                inserted = len(res.all())
                await db.commit()
        return {**status, "ok": True, "error": None, "fetched": len(rows), "inserted": inserted}

    async def poll_once(self) -> list[dict[str, Any]]:
        async with self.sm() as db:
            smap = symbol_map(list((await db.scalars(select(Instrument))).all()))
        results = []
        for p in self.providers:
            try:
                st = await self.poll_one(p, smap)
            except Exception as exc:  # noqa: BLE001 - one bad source must not stop the rest
                log.exception("news poll failed for %s", p.id)
                st = {"source": p.id, "name": p.name, "polled_at": datetime.now(UTC).isoformat(),
                      "ok": False, "error": type(exc).__name__, "fetched": 0, "inserted": 0}
            results.append(st)
        if results:
            await self.redis.hset(KEY_NEWS_STATUS,
                                  mapping={s["source"]: json.dumps(s) for s in results})
        new = sum(s["inserted"] for s in results)
        await self.redis.publish(CHANNEL_EVENTS, json.dumps(
            {"type": "news.updated", "inserted": new, "ts": datetime.now(UTC).isoformat()}))
        return results

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.poll_once()
            except Exception:  # noqa: BLE001 - e.g. the database is briefly unavailable
                log.exception("news cycle failed")
            self.trigger.clear()
            waiters = [asyncio.create_task(stop.wait()), asyncio.create_task(self.trigger.wait())]
            await asyncio.wait(waiters, timeout=self.interval, return_when=asyncio.FIRST_COMPLETED)
            for w in waiters:
                w.cancel()

    async def aclose(self) -> None:
        for p in self.providers:
            await p.aclose()
