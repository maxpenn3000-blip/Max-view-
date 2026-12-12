from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.api.deps import get_db, get_redis, get_settings_dep, require_owner
from app.core.config import Settings
from app.domain import ASSET_CLASS_LABELS, PREFERRED_ANALYSIS_TIMEFRAMES, FeedClass, Timeframe
from app.persistence.models import Instrument
from app.realtime import CHANNEL_COMMANDS, CHANNEL_EVENTS, KEY_WORKER_HEARTBEAT
from app.risk import execution_mode

router = APIRouter(tags=["system"])

FEED_CLASS_DESCRIPTIONS = {
    FeedClass.REALTIME: "Streamed as it happens from the provider/venue.",
    FeedClass.DELAYED: "Real data released after a fixed delay (shown in minutes).",
    FeedClass.HISTORICAL: "Completed bars or end-of-day values; not a live price.",
    FeedClass.SIMULATED: "Generated for testing or replay. Never a real market price.",
}


@router.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


async def _check_db(db: AsyncSession) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        await db.execute(text("SELECT 1"))
        latency = (time.perf_counter() - t0) * 1000
        migration = (await db.execute(text("SELECT version_num FROM alembic_version"))).scalar()
        timescale = bool((await db.execute(text(
            "SELECT 1 FROM pg_extension WHERE extname='timescaledb'"))).scalar())
        instruments = (await db.execute(select(func.count()).select_from(Instrument))).scalar()
        return {"ok": True, "latency_ms": round(latency, 2), "migration": migration,
                "timescaledb": timescale, "instruments": instruments}
    except Exception as exc:  # noqa: BLE001 - report, don't crash the status page
        return {"ok": False, "error": type(exc).__name__}


async def _check_redis(redis: Redis) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        await redis.ping()
        return {"ok": True, "latency_ms": round((time.perf_counter() - t0) * 1000, 2)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__}


async def _check_worker(redis: Redis, stale_after: float) -> dict[str, Any]:
    try:
        raw = await redis.get(KEY_WORKER_HEARTBEAT)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__}
    if not raw:
        return {"ok": False, "error": "no heartbeat"}
    beat = json.loads(raw)
    age = (datetime.now(UTC) - datetime.fromisoformat(beat["ts"])).total_seconds()
    return {"ok": age <= stale_after, "last_heartbeat_age_s": round(age, 2),
            "seq": beat.get("seq"), "version": beat.get("version")}


@router.get("/api/health/ready")
async def ready(response: Response, request: Request, db: AsyncSession = Depends(get_db),
                redis: Redis = Depends(get_redis)) -> dict[str, bool]:
    checks = {"database": (await _check_db(db))["ok"], "redis": (await _check_redis(redis))["ok"]}
    if not all(checks.values()):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return checks


@router.get("/api/system/status", dependencies=[Depends(require_owner)])
async def system_status(request: Request, db: AsyncSession = Depends(get_db),
                        redis: Redis = Depends(get_redis),
                        settings: Settings = Depends(get_settings_dep)) -> dict[str, Any]:
    database, cache, worker = await asyncio.gather(
        _check_db(db), _check_redis(redis),
        _check_worker(redis, settings.worker_stale_after_seconds))
    return {
        "server_time": datetime.now(UTC).isoformat(),
        "api": {"ok": True, "version": __version__,
                "uptime_s": round(time.monotonic() - request.app.state.started, 1),
                "websocket_clients": request.app.state.ws_clients},
        "database": database, "redis": cache, "worker": worker,
        "execution": execution_mode(),
    }


@router.post("/api/system/worker-ping", dependencies=[Depends(require_owner)])
async def worker_ping(redis: Redis = Depends(get_redis)) -> dict[str, Any]:
    """Round trip API -> Redis -> worker -> Redis -> API, to prove the components talk."""
    ping_id = uuid.uuid4().hex
    pubsub = redis.pubsub()
    try:
        await pubsub.subscribe(CHANNEL_EVENTS)
        t0 = time.perf_counter()
        await redis.publish(CHANNEL_COMMANDS, json.dumps({"type": "ping", "id": ping_id}))
        deadline = t0 + 3.0
        while time.perf_counter() < deadline:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.25)
            if msg:
                evt = json.loads(msg["data"])
                if evt.get("type") == "worker.pong" and evt.get("id") == ping_id:
                    elapsed_ms = (time.perf_counter() - t0) * 1000
                    return {"ok": True, "round_trip_ms": round(elapsed_ms, 2)}
    finally:
        await pubsub.aclose()
    raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "worker did not answer within 3 s")


@router.get("/api/meta", dependencies=[Depends(require_owner)])
async def meta() -> dict[str, Any]:
    return {
        "asset_classes": [{"id": k.value, "label": v} for k, v in ASSET_CLASS_LABELS.items()],
        "timeframes": [t.value for t in Timeframe],
        "preferred_timeframes": [t.value for t in PREFERRED_ANALYSIS_TIMEFRAMES],
        "feed_classes": [{"id": k.value, "description": v}
                         for k, v in FEED_CLASS_DESCRIPTIONS.items()],
        "execution": execution_mode(),
    }
