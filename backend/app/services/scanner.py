"""Market scanner: builds per-instrument snapshots for the heatmap and screener.

Runs in the worker. Uses only real data from the candle service; an instrument without a
ready source is reported as such, never filled in.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain import Candle, Timeframe
from app.marketdata.service import AllSourcesFailed, CandleService, ChartData, NoSource
from app.persistence.models import Instrument
from app.realtime import CHANNEL_EVENTS
from app.services.detections import record_detections
from app.ta.engine import WINDOW_DEPENDENT_KINDS, analyze
from app.ta.model import Status
from app.ta.snapshot import daily_metrics

log = logging.getLogger("traderview.scanner")

KEY_SNAPSHOTS = "tv:snapshots"  # hash: symbol -> snapshot JSON
KEY_SNAPSHOTS_META = "tv:snapshots:meta"
SCAN_TIMEFRAMES = (Timeframe.M15, Timeframe.M30, Timeframe.H4)  # preferred analysis timeframes
RECENT_BARS = 3  # a detection is "recent" if it completed within the last N bars


def chart_candles(data: ChartData) -> tuple[list[Candle], bool]:
    """Candles from a chart payload; a line series becomes close-only bars (has_ohlc False)."""
    if data.kind == "candles":
        return data.candles, True
    return [Candle(ts=p.ts, open=p.value, high=p.value, low=p.value, close=p.value)
            for p in data.points], False


def _prov(data: ChartData) -> dict[str, Any]:
    p = data.provenance
    return {"source": p.source, "feed_class": p.feed_class.value, "delay_seconds": p.delay_seconds,
            "as_of": p.as_of.isoformat()}


class Scanner:
    def __init__(self, sm: async_sessionmaker[AsyncSession], redis: Redis,
                 candles: CandleService, interval: float = 300.0, concurrency: int = 3) -> None:
        self.sm, self.redis, self.candles, self.interval = sm, redis, candles, interval
        self.sem = asyncio.Semaphore(concurrency)
        self.trigger = asyncio.Event()

    async def scan_one(self, inst: Instrument) -> dict[str, Any]:
        base = {"symbol": inst.symbol, "computed_at": datetime.now(UTC).isoformat()}
        try:
            daily = await self.candles.get(inst.symbol, Timeframe.D1, 260)
        except NoSource as exc:
            return {**base, "status": "no_source", "reason": exc.reason}
        except AllSourcesFailed as exc:
            return {**base, "status": "error", "reason": "All sources failed",
                    "attempts": exc.attempts}
        bars, ohlc = chart_candles(daily)
        snap: dict[str, Any] = {**base, "status": "ok", "kind": daily.kind,
                                "provenance": _prov(daily),
                                "metrics": daily_metrics(bars, has_ohlc=ohlc), "recent": []}
        if daily.kind != "candles":
            return snap
        for tf in SCAN_TIMEFRAMES:
            try:
                data = await self.candles.get(inst.symbol, tf, 300)
            except (NoSource, AllSourcesFailed):
                continue
            a = await asyncio.to_thread(analyze, data.candles, symbol=inst.symbol, timeframe=tf,
                                        asset_class=inst.asset_class)
            await record_detections(self.sm, inst.id, a.detections, source=data.provenance.source,
                                    feed_class=data.provenance.feed_class.value)
            if a.last_closed_bar is None:
                continue
            cutoff = a.last_closed_bar + tf.duration - RECENT_BARS * tf.duration
            for d in a.detections:
                if (d.detected_at > cutoff and d.status is not Status.INVALIDATED
                        and d.kind not in WINDOW_DEPENDENT_KINDS):
                    snap["recent"].append({"id": d.id, "timeframe": tf.value, "kind": d.kind.value,
                                           "direction": d.direction.value, "status": d.status.value,
                                           "detected_at": d.detected_at.isoformat()})
        return snap

    async def _guarded(self, inst: Instrument) -> dict[str, Any]:
        async with self.sem:
            try:
                return await self.scan_one(inst)
            except Exception as exc:  # noqa: BLE001 - one bad instrument must not stop a scan
                log.exception("scan failed for %s", inst.symbol)
                return {"symbol": inst.symbol, "status": "error", "reason": type(exc).__name__,
                        "computed_at": datetime.now(UTC).isoformat()}

    async def run_once(self) -> dict[str, Any]:
        t0 = time.monotonic()
        async with self.sm() as db:
            insts = list((await db.scalars(select(Instrument).order_by(Instrument.symbol))).all())
        # Only instruments with a ready source are fetched; the rest are reported by the API.
        todo = [i for i in insts if self.candles.sources_for(i)]
        snaps = await asyncio.gather(*(self._guarded(i) for i in todo))
        if snaps:
            await self.redis.hset(KEY_SNAPSHOTS,
                                  mapping={s["symbol"]: json.dumps(s) for s in snaps})
        stale = {i.symbol for i in insts} - {s["symbol"] for s in snaps}
        if stale:
            await self.redis.hdel(KEY_SNAPSHOTS, *stale)
        meta = {"finished_at": datetime.now(UTC).isoformat(),
                "duration_s": round(time.monotonic() - t0, 2), "scanned": len(snaps),
                "ok": sum(1 for s in snaps if s["status"] == "ok"),
                "errors": sum(1 for s in snaps if s["status"] == "error"),
                "interval_s": self.interval}
        await self.redis.set(KEY_SNAPSHOTS_META, json.dumps(meta))
        await self.redis.publish(CHANNEL_EVENTS, json.dumps({"type": "snapshots.updated", **meta}))
        return meta

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                meta = await self.run_once()
                log.info("scan: %s", meta)
            except Exception:  # noqa: BLE001
                log.exception("scan cycle failed")
            self.trigger.clear()
            waiters = [asyncio.create_task(stop.wait()), asyncio.create_task(self.trigger.wait())]
            await asyncio.wait(waiters, timeout=self.interval, return_when=asyncio.FIRST_COMPLETED)
            for w in waiters:
                w.cancel()
