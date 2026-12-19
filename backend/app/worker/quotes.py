"""Live quotes and alert evaluation (worker side).

* Which symbols: those a browser currently shows (interest set in Redis, expiring)
  plus every symbol with an active alert.
* Where from: the first ready source in preference order whose stream is healthy.
  Streaming venues (Coinbase, Kraken) use WebSockets with reconnect + back-off;
  others are polled within their rate limits.
* Output: ``quote`` events on the bus, the last quote per symbol in Redis, and
  ``alert.triggered`` events after the alert row is atomically updated + audited.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.alerts import Observation, crosses, observe
from app.domain import Quote
from app.marketdata.base import Capability, MarketDataProvider
from app.marketdata.resilience import backoff_delays
from app.marketdata.service import SOURCE_PREFERENCE
from app.persistence.models import Alert, AuditLog, Instrument
from app.realtime import (
    CHANNEL_EVENTS,
    KEY_QUOTE_INTEREST,
    LAST_QUOTE_TTL,
    key_last_quote,
)

log = logging.getLogger("traderview.quotes")

POLL_SECONDS = {"oanda": 2.0, "alpaca": 5.0}
DEFAULT_POLL = 5.0
FAILS_BEFORE_DOWN = 3
DOWN_SECONDS = 60.0


@dataclass
class ActiveAlert:
    id: int
    symbol: str
    direction: str
    price: Decimal


def quote_event(symbol: str, q: Quote) -> dict:
    p = q.provenance
    s = lambda v: None if v is None else str(v)  # noqa: E731
    return {"type": "quote", "symbol": symbol, "bid": s(q.bid), "ask": s(q.ask),
            "last": s(q.last), "source": p.source, "feed_class": p.feed_class.value,
            "delay_seconds": p.delay_seconds, "as_of": p.as_of.isoformat(), "note": p.note}


class QuoteHub:
    def __init__(self, redis: Redis, sm: async_sessionmaker[AsyncSession],
                 providers: dict[str, MarketDataProvider], *,
                 refresh_seconds: float = 2.0, alert_reload_seconds: float = 10.0,
                 publish_min_interval: float = 0.25,
                 clock: Callable[[], float] = time.time,
                 extra_symbols: Callable[[], set[str]] | None = None,
                 quote_hooks: list[Callable[[str, Quote], Awaitable[None]]] | None = None
                 ) -> None:
        self.redis, self.sm, self.providers = redis, sm, providers
        # e.g. paper positions and orders: streamed even when no browser is watching
        self.extra_symbols = extra_symbols or (lambda: set())
        self.quote_hooks = quote_hooks or []
        self.refresh_seconds, self.alert_reload_seconds = refresh_seconds, alert_reload_seconds
        self.publish_min_interval, self.clock = publish_min_interval, clock
        self.mappings: dict[str, dict[str, str]] = {}  # symbol -> {provider: provider_symbol}
        self.reverse: dict[tuple[str, str], str] = {}  # (provider, psym) -> symbol
        self.alerts: dict[str, list[ActiveAlert]] = {}
        self.prev: dict[str, Observation] = {}
        self.last_published: dict[str, float] = {}
        self.fail_count: dict[str, int] = {}
        self.down_until: dict[str, float] = {}
        self.tasks: dict[str, tuple[frozenset[str], asyncio.Task]] = {}
        self.reload_alerts = asyncio.Event()
        self._last_alert_load = 0.0

    # ------------------------------------------------------------------ setup / routing
    async def load_mappings(self) -> None:
        async with self.sm() as db:
            insts = (await db.scalars(select(Instrument).where(Instrument.active))).all()
        self.mappings = {i.symbol: {p.provider: p.provider_symbol for p in i.provider_symbols}
                         for i in insts}
        self.reverse = {(pid, psym): sym for sym, m in self.mappings.items()
                        for pid, psym in m.items()}

    async def load_alerts(self) -> None:
        async with self.sm() as db:
            rows = (await db.scalars(select(Alert).where(Alert.status == "active"))).all()
        alerts: dict[str, list[ActiveAlert]] = {}
        for a in rows:
            alerts.setdefault(a.instrument.symbol, []).append(
                ActiveAlert(a.id, a.instrument.symbol, a.direction, a.price))
        self.alerts = alerts
        self._last_alert_load = self.clock()

    def quotable(self, pid: str) -> bool:
        p = self.providers.get(pid)
        return (p is not None and not p.line_series
                and Capability.QUOTES in p.descriptor.capabilities
                and self.down_until.get(pid, 0) <= self.clock())

    def route(self, symbol: str) -> tuple[str, str] | None:
        m = self.mappings.get(symbol, {})
        order = [p for p in SOURCE_PREFERENCE if p in m] + [p for p in m
                                                             if p not in SOURCE_PREFERENCE]
        for pid in order:
            if self.quotable(pid):
                return pid, m[pid]
        return None

    async def wanted(self) -> set[str]:
        now = self.clock()
        await self.redis.zremrangebyscore(KEY_QUOTE_INTEREST, "-inf", now)
        syms = set(await self.redis.zrangebyscore(KEY_QUOTE_INTEREST, now, "+inf"))
        return syms | set(self.alerts) | self.extra_symbols()

    def plan(self, symbols: set[str]) -> dict[str, frozenset[str]]:
        by_src: dict[str, set[str]] = {}
        for s in symbols:
            r = self.route(s)
            if r:
                by_src.setdefault(r[0], set()).add(r[1])
        return {pid: frozenset(ps) for pid, ps in by_src.items()}

    # ------------------------------------------------------------------ quote handling
    async def on_quote(self, pid: str, q: Quote) -> None:
        symbol = self.reverse.get((pid, q.symbol))
        if symbol is None:
            return
        self.fail_count[pid] = 0
        ev = quote_event(symbol, q)
        payload = json.dumps(ev)
        await self.redis.set(key_last_quote(symbol), payload, ex=LAST_QUOTE_TTL)
        now = self.clock()
        if now - self.last_published.get(symbol, 0) >= self.publish_min_interval:
            self.last_published[symbol] = now
            await self.redis.publish(CHANNEL_EVENTS, payload)
        await self.evaluate(symbol, q)
        for hook in self.quote_hooks:
            try:
                await hook(symbol, q)
            except Exception:  # noqa: BLE001 - a hook must never stop the quote stream
                log.exception("quote hook failed for %s", symbol)

    async def evaluate(self, symbol: str, q: Quote) -> None:
        obs = observe(q)
        if obs is None:
            return
        prev = self.prev.get(symbol)
        self.prev[symbol] = obs
        for a in list(self.alerts.get(symbol, [])):
            if crosses(a.direction, a.price, prev, obs):
                await self.trigger(a, q, obs)

    async def trigger(self, a: ActiveAlert, q: Quote, obs: Observation) -> None:
        p = q.provenance
        async with self.sm() as db:
            done = await db.scalar(
                update(Alert).where(Alert.id == a.id, Alert.status == "active").values(
                    status="triggered", triggered_at=p.as_of, trigger_price=obs.price,
                    trigger_source=p.source, trigger_feed_class=p.feed_class.value,
                ).returning(Alert.id))
            if done is None:  # cancelled or already fired meanwhile
                await db.rollback()
            else:
                db.add(AuditLog(actor="worker", action="alert.triggered", detail={
                    "alert_id": a.id, "symbol": a.symbol, "direction": a.direction,
                    "level": str(a.price), "price": str(obs.price), "source": p.source,
                    "feed_class": p.feed_class.value, "quote_time": p.as_of.isoformat()}))
                await db.commit()
        self.alerts[a.symbol] = [x for x in self.alerts.get(a.symbol, []) if x.id != a.id]
        if done is not None:
            log.info("alert %s triggered: %s %s %s at %s (%s)", a.id, a.symbol, a.direction,
                     a.price, obs.price, p.source)
            await self.redis.publish(CHANNEL_EVENTS, json.dumps({
                "type": "alert.triggered", "id": a.id, "symbol": a.symbol,
                "direction": a.direction, "level": str(a.price), "price": str(obs.price),
                "source": p.source, "feed_class": p.feed_class.value,
                "as_of": p.as_of.isoformat()}))

    # ------------------------------------------------------------------ source tasks
    def _failed(self, pid: str, exc: BaseException) -> None:
        n = self.fail_count.get(pid, 0) + 1
        self.fail_count[pid] = n
        log.warning("%s quotes failed (%d): %s", pid, n, exc)
        if n >= FAILS_BEFORE_DOWN:
            self.down_until[pid] = self.clock() + DOWN_SECONDS
            log.warning("%s marked down for %ss; symbols move to the next source", pid,
                        DOWN_SECONDS)

    async def _stream(self, pid: str, psyms: frozenset[str]) -> None:
        prov = self.providers[pid]
        delays = backoff_delays(base=1.0, cap=30.0)
        while True:
            try:
                async for q in prov.stream_quotes(sorted(psyms)):
                    await self.on_quote(pid, q)
                    delays = backoff_delays(base=1.0, cap=30.0)
                raise ConnectionError("stream ended")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - any failure -> reconnect with back-off
                self._failed(pid, exc)
                await asyncio.sleep(next(delays))

    async def _poll(self, pid: str, psyms: frozenset[str]) -> None:
        prov = self.providers[pid]
        interval = POLL_SECONDS.get(pid, DEFAULT_POLL)
        while True:
            for ps in sorted(psyms):
                try:
                    await self.on_quote(pid, await prov.get_quote(ps))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    self._failed(pid, exc)
            await asyncio.sleep(interval)

    def _start(self, pid: str, psyms: frozenset[str]) -> asyncio.Task:
        streams = Capability.STREAM in self.providers[pid].descriptor.capabilities
        coro = self._stream(pid, psyms) if streams else self._poll(pid, psyms)
        return asyncio.create_task(coro, name=f"quotes:{pid}")

    async def reconcile(self) -> None:
        if self.reload_alerts.is_set() or (
                self.clock() - self._last_alert_load >= self.alert_reload_seconds):
            self.reload_alerts.clear()
            await self.load_alerts()
        plan = self.plan(await self.wanted())
        for pid in list(self.tasks):
            psyms, task = self.tasks[pid]
            if plan.get(pid) != psyms or task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
                del self.tasks[pid]
        for pid, psyms in plan.items():
            if pid not in self.tasks:
                self.tasks[pid] = (psyms, self._start(pid, psyms))

    async def run(self, stop: asyncio.Event) -> None:
        await self.load_mappings()
        await self.load_alerts()
        try:
            while not stop.is_set():
                try:
                    await self.reconcile()
                except Exception:  # noqa: BLE001 - keep the hub alive; log and retry
                    log.exception("quote hub reconcile failed")
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=self.refresh_seconds)
        finally:
            for _, task in self.tasks.values():
                task.cancel()
            await asyncio.gather(*(t for _, t in self.tasks.values()), return_exceptions=True)
            self.tasks.clear()
