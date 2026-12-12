from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from redis.asyncio import Redis

from app import __version__
from app.api.routes import auth, layouts, market, system, ws
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.marketdata.registry import ProviderRegistry
from app.marketdata.resilience import TokenBucket
from app.persistence.db import make_engine, make_sessionmaker

_SECRET_FIELDS = {
    "TV_OANDA_API_TOKEN": "oanda_api_token", "TV_ALPACA_KEY_ID": "alpaca_key_id",
    "TV_ALPACA_SECRET_KEY": "alpaca_secret_key", "TV_FRED_API_KEY": "fred_api_key",
    "TV_EIA_API_KEY": "eia_api_key", "TV_FINNHUB_API_KEY": "finnhub_api_key",
    "TV_MASSIVE_API_KEY": "massive_api_key", "TV_DATABENTO_API_KEY": "databento_api_key",
}


def build_registry(settings: Settings) -> ProviderRegistry:
    secrets = {env: getattr(settings, attr).get_secret_value()
               for env, attr in _SECRET_FIELDS.items()}
    # Paid providers stay disabled: approval is a code/config change made with the owner.
    return ProviderRegistry(secrets=secrets, approved_paid=frozenset())


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.require_secrets()
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(settings.database_url)
        app.state.settings = settings
        app.state.engine = engine
        app.state.sessionmaker = make_sessionmaker(engine)
        app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
        app.state.registry = build_registry(settings)
        app.state.login_limiter = TokenBucket.per_minute(settings.login_attempts_per_minute)
        app.state.started = time.monotonic()
        app.state.ws_clients = 0
        try:
            yield
        finally:
            await app.state.redis.aclose()
            await engine.dispose()

    is_prod = settings.env == "production"
    app = FastAPI(title="TraderView API", version=__version__, lifespan=lifespan,
                  docs_url=None if is_prod else "/api/docs",
                  openapi_url=None if is_prod else "/api/openapi.json", redoc_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    for r in (system.router, auth.router, market.router, layouts.router, ws.router):
        app.include_router(r)
    return app
