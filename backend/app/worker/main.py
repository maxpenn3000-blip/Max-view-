"""Worker process: heartbeat, commands, live quotes and alert evaluation.

Run: ``python -m app.worker.main``
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from datetime import UTC, datetime
from decimal import Decimal

from redis.asyncio import Redis

from app import __version__
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.marketdata.factory import build_providers, build_registry
from app.marketdata.service import CandleService
from app.persistence.db import make_engine, make_sessionmaker
from app.realtime import CHANNEL_COMMANDS, CHANNEL_EVENTS, KEY_WORKER_HEARTBEAT
from app.risk.engine import RiskEngine
from app.services.news import NewsPoller, build_news_providers
from app.services.scanner import Scanner
from app.worker.paper import PaperWatcher
from app.worker.quotes import QuoteHub

log = logging.getLogger("traderview.worker")


def _now() -> str:
    return datetime.now(UTC).isoformat()


async def heartbeat_loop(redis: Redis, interval: float, ttl: float, stop: asyncio.Event) -> None:
    seq = 0
    while not stop.is_set():
        seq += 1
        beat = {"type": "worker.heartbeat", "ts": _now(), "seq": seq, "pid": os.getpid(),
                "version": __version__}
        payload = json.dumps(beat)
        await redis.set(KEY_WORKER_HEARTBEAT, payload, ex=max(1, int(ttl)))
        await redis.publish(CHANNEL_EVENTS, payload)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass


async def command_loop(redis: Redis, stop: asyncio.Event,
                       hub: QuoteHub | None = None, scanner: Scanner | None = None,
                       news: NewsPoller | None = None,
                       paper: PaperWatcher | None = None) -> None:
    pubsub = redis.pubsub()
    await pubsub.subscribe(CHANNEL_COMMANDS)
    try:
        while not stop.is_set():
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if not msg:
                continue
            try:
                cmd = json.loads(msg["data"])
            except (TypeError, json.JSONDecodeError):
                log.warning("ignoring malformed command")
                continue
            if cmd.get("type") == "ping" and isinstance(cmd.get("id"), str):
                await redis.publish(CHANNEL_EVENTS, json.dumps(
                    {"type": "worker.pong", "id": cmd["id"], "ts": _now()}))
            elif cmd.get("type") == "alerts.changed" and hub is not None:
                # Load now: an alert must be live within milliseconds of being created,
                # not on the hub's next cycle (the market can move through it meanwhile).
                try:
                    await hub.load_alerts()
                except Exception:  # noqa: BLE001 - fall back to the periodic reload
                    log.exception("alert reload failed")
                hub.reload_alerts.set()  # also re-plan which symbols to stream
            elif cmd.get("type") == "scanner.run" and scanner is not None:
                scanner.trigger.set()
            elif cmd.get("type") == "news.poll" and news is not None:
                news.trigger.set()
            elif cmd.get("type") == "paper.changed" and paper is not None:
                paper.reload.set()
                if hub is not None:
                    hub.reload_alerts.set()  # re-plan streams for new paper symbols
    finally:
        await pubsub.aclose()


async def run(stop: asyncio.Event | None = None) -> None:
    settings = get_settings()
    stop = stop or asyncio.Event()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    engine = make_engine(settings.database_url)
    registry = build_registry(settings)
    providers = build_providers(settings, registry)
    sm = make_sessionmaker(engine)
    risk = RiskEngine(sm, redis, starting_balance=Decimal(str(settings.paper_starting_balance)))
    paper = PaperWatcher(risk)
    hub = QuoteHub(redis, sm, providers,
                   extra_symbols=paper.symbols if settings.worker_paper else None,
                   quote_hooks=[paper.on_quote] if settings.worker_paper else None)
    scanner = Scanner(sm, redis, CandleService(sm, redis, providers),
                      interval=settings.scanner_interval_seconds)
    news = NewsPoller(sm, redis, build_news_providers(settings, registry),
                      interval=settings.news_interval_seconds)
    log.info("worker %s starting (paper-only build); quote sources: %s", __version__,
             ", ".join(sorted(providers)) or "none")
    try:
        await asyncio.gather(
            heartbeat_loop(redis, settings.worker_heartbeat_seconds,
                           settings.worker_stale_after_seconds, stop),
            command_loop(redis, stop, hub, scanner, news, paper),
            *([hub.run(stop)] if settings.worker_quotes else []),
            *([scanner.run(stop)] if settings.worker_scanner else []),
            *([news.run(stop)] if settings.worker_news else []),
            *([paper.run(stop)] if settings.worker_paper else []),
        )
    finally:
        await news.aclose()
        for p in providers.values():
            await p.aclose()
        await engine.dispose()
        await redis.aclose()
        log.info("worker stopped")


def main() -> None:
    configure_logging()
    stop = asyncio.Event()

    async def _runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await run(stop)

    asyncio.run(_runner())


if __name__ == "__main__":
    main()
