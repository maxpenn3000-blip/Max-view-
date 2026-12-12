"""WebSocket gateway: forwards bus events (worker heartbeats now; quotes and fills later)."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app import __version__
from app.api.deps import ws_authenticated
from app.realtime import CHANNEL_EVENTS

router = APIRouter()
log = logging.getLogger("traderview.ws")

MAX_CLIENTS = 16  # single-user terminal: a few tabs at most; protects the Redis pool


@router.websocket("/ws/events")
async def events(ws: WebSocket) -> None:
    if not ws_authenticated(ws):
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

        async def drain() -> None:  # client messages; mostly to notice disconnects
            while True:
                if await ws.receive_text() == "ping":
                    await ws.send_text(json.dumps({"type": "pong"}))

        tasks = [asyncio.create_task(pump()), asyncio.create_task(drain())]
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
