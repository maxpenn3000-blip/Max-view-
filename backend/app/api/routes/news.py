"""News headlines (stored by the worker) and the state of each news source."""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from redis.asyncio import Redis
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_redis, get_registry, require_owner
from app.marketdata.registry import ProviderRegistry
from app.persistence.models import NewsItem
from app.realtime import CHANNEL_COMMANDS
from app.services.news import KEY_NEWS_STATUS, news_sources

router = APIRouter(prefix="/api/news", tags=["news"], dependencies=[Depends(require_owner)])


def _item(n: NewsItem) -> dict[str, Any]:
    return {"id": n.id, "source": n.source, "publisher": n.publisher,
            "published_at": n.published_at.isoformat(), "headline": n.headline,
            "summary": n.summary, "url": n.url, "author": n.author, "symbols": n.symbols,
            "categories": n.categories, "fetched_at": n.fetched_at.isoformat()}


@router.get("")
async def news(symbol: str | None = Query(None, max_length=32),
               source: str | None = Query(None, max_length=32),
               category: str | None = Query(None, max_length=32),
               q: str | None = Query(None, max_length=100),
               before: datetime | None = None,
               limit: int = Query(50, ge=1, le=200),
               db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    stmt = select(NewsItem).order_by(NewsItem.published_at.desc(), NewsItem.id).limit(limit)
    if symbol:
        stmt = stmt.where(NewsItem.symbols.contains([symbol]))
    if source:
        stmt = stmt.where(NewsItem.source == source)
    if category:
        stmt = stmt.where(NewsItem.categories.contains([category]))
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(NewsItem.headline.ilike(like), NewsItem.summary.ilike(like)))
    if before is not None:
        if before.tzinfo is None:
            raise HTTPException(422, "before must include a timezone")
        stmt = stmt.where(NewsItem.published_at < before)
    rows = (await db.scalars(stmt)).all()
    return {"items": [_item(n) for n in rows],
            "next_before": rows[-1].published_at.isoformat() if len(rows) == limit else None}


@router.get("/sources")
async def sources(request: Request, redis: Redis = Depends(get_redis),
                  registry: ProviderRegistry = Depends(get_registry)) -> dict[str, Any]:
    status = await redis.hgetall(KEY_NEWS_STATUS)
    out = []
    for s in news_sources(request.app.state.settings, registry):
        st = json.loads(status[s.id]) if s.id in status else None
        out.append({**dataclasses.asdict(s), "last_poll": st})
    return {"sources": out,
            "note": "Headlines link to the publisher. Nothing is summarised, scored or rewritten."}


@router.post("/refresh", status_code=202)
async def refresh(redis: Redis = Depends(get_redis)) -> dict[str, str]:
    await redis.publish(CHANNEL_COMMANDS, json.dumps({"type": "news.poll"}))
    return {"status": "requested"}
