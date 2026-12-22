"""WebSocket gateway: forwards bus events (heartbeats, quotes, alerts) to the browser.

Clients declare which symbols they display with ``{"op": "subscribe", "symbols": [...]}``.
The gateway keeps that interest alive in Redis while the socket is open; the worker
streams quotes only for symbols someone is looking at (or that have active alerts).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app import __version__
from app.api.deps import ws_authenticated
from app.api.origin import cross_origin_reason
from app.persistence.models import Instrument
from app.realtime import (
    CHANNEL_EVENTS,
    KEY_QUOTE_INTEREST,
    QUOTE_INTEREST_TTL,
    key_last_quote,
)

router = APIRouter()
log = logging.getLogger("traderview.ws")

MAX_CLIENTS = 16  # single-user terminal: a few tabs at most; protects the Redis pool
MAX_SYMBOLS = 20  # per connection (4 panes + watchlist)


async def _known(app, symbols: list[str]) -> list[str]:  # type: ignore[no-untyped-def]
    async with app.state.sessionmaker() as db:
        rows = await db.scalars(select(Instrument.symbol).where(Instrument.symbol.in_(symbols)))
        return sorted(set(rows.all()))


@router.websocket("/ws/events")
async def events(ws: WebSocket) -> None:
    reason = cross_origin_reason("WEBSOCKET", ws.headers,
                                 ws.app.state.settings.extra_origins())
    if reason is not None:
        await ws.close(code=4403, reason="cross-origin connection refused")
        return
    if not await ws_authenticated(ws):
        await ws.close(code=4401, reason="authentication required")  # rejected pre-handshake
        return
    app = ws.app
    if app.state.ws_clients >= MAX_CLIENTS:
        await ws.close(code=1013, reason="too many connections")
        return
    await ws.accept()
    app.state.ws_clients += 1
    pubsub = app.state.redis.pubsub()
    # Everything after this point is inside try/finally: a client that drops at any
    # moment (even during setup) must release its Redis subscription.
    try:
        await pubsub.subscribe(CHANNEL_EVENTS)
        await ws.send_json({"type": "hello", "ts": datetime.now(UTC).isoformat(),
                            "version": __version__})

        async def pump() -> None:
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg:
                    await ws.send_text(msg["data"])

        redis = app.state.redis
        interest: list[str] = []

        async def touch() -> None:
            if interest:
                expiry = time.time() + QUOTE_INTEREST_TTL
                await redis.zadd(KEY_QUOTE_INTEREST, dict.fromkeys(interest, expiry))

        async def drain() -> None:  # client messages: ping, subscribe
            nonlocal interest
            while True:
                raw = await ws.receive_text()
                if raw == "ping":
                    await ws.send_text(json.dumps({"type": "pong"}))
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict) or msg.get("op") != "subscribe":
                    continue
                syms = msg.get("symbols")
                if not isinstance(syms, list):
                    continue
                syms = [s for s in syms if isinstance(s, str) and len(s) <= 32]
                interest = await _known(app, syms[:MAX_SYMBOLS]) if syms else []
                await touch()
                await ws.send_json({"type": "subscribed", "symbols": interest})
                for s in interest:  # last known quote, with its original timestamp
                    if last := await redis.get(key_last_quote(s)):
                        await ws.send_text(last)

        async def keepalive() -> None:
            while True:
                await asyncio.sleep(QUOTE_INTEREST_TTL / 3)
                await touch()

        tasks = [asyncio.create_task(pump()), asyncio.create_task(drain()),
                 asyncio.create_task(keepalive())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if (exc := t.exception()) and not isinstance(exc, WebSocketDisconnect):
                    log.info("websocket closed: %r", exc)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.aclose()
        app.state.ws_clients -= 1
