from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app import __version__
from app.api.origin import cross_origin_reason
from app.api.ratelimit import LoginLimiter
from app.api.routes import (
    alerts,
    analysis,
    auth,
    candles,
    intel,
    journal,
    layouts,
    market,
    news,
    paper,
    system,
    ws,
)
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.marketdata.base import MarketDataProvider
from app.marketdata.factory import build_providers, build_registry
from app.marketdata.service import CandleService
from app.persistence.db import make_engine, make_sessionmaker
from app.risk.engine import RiskEngine


def create_app(settings: Settings | None = None, *,
               providers: dict[str, MarketDataProvider] | None = None) -> FastAPI:
    """``providers`` overrides the adapters built from the registry (tests only)."""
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
        app.state.providers = (providers if providers is not None
                               else build_providers(settings, app.state.registry))
        app.state.candles = CandleService(app.state.sessionmaker, app.state.redis,
                                          app.state.providers)
        app.state.risk = RiskEngine(app.state.sessionmaker, app.state.redis,
                                    starting_balance=Decimal(str(settings.paper_starting_balance)))
        app.state.login_limiter = LoginLimiter(settings.login_attempts_per_minute,
                                               settings.login_attempts_global_per_minute)
        app.state.started = time.monotonic()
        app.state.ws_clients = 0
        try:
            yield
        finally:
            for p in app.state.providers.values():
                await p.aclose()
            await app.state.redis.aclose()
            await engine.dispose()

    is_prod = settings.env == "production"
    app = FastAPI(title="TraderView API", version=__version__, lifespan=lifespan,
                  docs_url=None if is_prod else "/api/docs",
                  openapi_url=None if is_prod else "/api/openapi.json", redoc_url=None)

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        reason = cross_origin_reason(request.method, request.headers, settings.extra_origins())
        if reason is not None:
            return JSONResponse({"detail": reason}, status_code=403)
        response: Response = await call_next(request)
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    for r in (system.router, auth.router, market.router, candles.router, analysis.router,
              intel.router, news.router, alerts.router, paper.router, journal.router,
              layouts.router, ws.router):
        app.include_router(r)
    return app
