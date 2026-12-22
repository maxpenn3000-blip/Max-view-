from __future__ import annotations

import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Depends, HTTPException, Request, WebSocket, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import session_claims
from app.marketdata.registry import ProviderRegistry

SESSION_COOKIE = "tv_session"


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


def get_registry(request: Request) -> ProviderRegistry:
    return request.app.state.registry


REVOKED_PREFIX = "tv:auth:revoked:"  # + jti, kept until the token would have expired
EPOCH_KEY = "tv:auth:epoch"  # tokens issued before this unix time (ms) are invalid


async def active_claims(token: str | None, settings: Settings, redis: Redis) -> dict | None:
    """Claims of a valid, unexpired, unrevoked session token. Fails closed: if Redis can't
    be reached, the session is treated as invalid."""
    if not token:
        return None
    claims = session_claims(token, settings.secret_key.get_secret_value())
    if claims is None:
        return None
    try:
        revoked, epoch = await redis.mget(REVOKED_PREFIX + str(claims.get("jti")), EPOCH_KEY)
    except Exception:
        return None
    if revoked is not None:
        return None
    if epoch is not None and float(claims.get("iat", 0)) <= float(epoch):
        return None
    return claims


async def is_authenticated(token: str | None, settings: Settings, redis: Redis) -> bool:
    return await active_claims(token, settings, redis) is not None


async def revoke(claims: dict[str, Any], redis: Redis) -> None:
    ttl = max(1, int(claims["exp"] - time.time()))
    await redis.set(REVOKED_PREFIX + str(claims["jti"]), "1", ex=ttl)


async def require_owner(request: Request,
                        settings: Settings = Depends(get_settings_dep)) -> str:
    if not await is_authenticated(request.cookies.get(SESSION_COOKIE), settings,
                                  request.app.state.redis):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")
    return "owner"


async def ws_authenticated(ws: WebSocket) -> bool:
    return await is_authenticated(ws.cookies.get(SESSION_COOKIE), ws.app.state.settings,
                                  ws.app.state.redis)
