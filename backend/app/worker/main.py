"""Worker process. Milestone 2: heartbeat + command handling over Redis.

Run: ``python -m app.worker.main``
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from datetime import UTC, datetime

from redis.asyncio import Redis

from app import __version__
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.realtime import CHANNEL_COMMANDS, CHANNEL_EVENTS, KEY_WORKER_HEARTBEAT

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


async def command_loop(redis: Redis, stop: asyncio.Event) -> None:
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
    finally:
        await pubsub.aclose()


async def run(stop: asyncio.Event | None = None) -> None:
    settings = get_settings()
    stop = stop or asyncio.Event()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    log.info("worker %s starting (paper-only build)", __version__)
    try:
        await asyncio.gather(
            heartbeat_loop(redis, settings.worker_heartbeat_seconds,
                           settings.worker_stale_after_seconds, stop),
            command_loop(redis, stop),
        )
    finally:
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
