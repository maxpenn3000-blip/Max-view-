from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Depends, HTTPException, Request, WebSocket, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import verify_session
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


def is_authenticated(token: str | None, settings: Settings) -> bool:
    return bool(token) and verify_session(token, settings.secret_key.get_secret_value())


def require_owner(request: Request, settings: Settings = Depends(get_settings_dep)) -> str:
    if not is_authenticated(request.cookies.get(SESSION_COOKIE), settings):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")
    return "owner"


def ws_authenticated(ws: WebSocket) -> bool:
    return is_authenticated(ws.cookies.get(SESSION_COOKIE), ws.app.state.settings)
