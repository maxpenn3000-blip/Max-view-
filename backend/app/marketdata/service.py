"""Chart data service: source selection, DB cache, failover and aggregation.

Rules this module enforces:

* One series = one source. Bars from different vendors are never mixed.
* Only *closed* bars are cached. The still-forming tail is always fetched live.
* Timeframes a vendor lacks are built from that vendor's smaller real bars.
* Missing data is reported (gaps, notes, failed attempts), never filled in.
* If every source fails the caller gets an error, never substitute values.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain import AssetClass, Candle, CandleSeries, LineSeries, Provenance, Timeframe
from app.marketdata.aggregate import aggregate_candles
from app.marketdata.base import CapabilityNotAvailable, MarketDataProvider
from app.marketdata.http import ProviderError
from app.marketdata.timeframes import bucket_start, plan_source_timeframe
from app.persistence.models import CandleFetch, CandleRow, Instrument

log = logging.getLogger("traderview.marketdata")

#: Preference order when an instrument is mapped to several ready sources.
SOURCE_PREFERENCE = ("coinbase", "kraken", "oanda", "alpaca", "fred")
#: Bars this close to "now" are re-fetched live, giving vendors time to finalise them.
FINALISE_GRACE = timedelta(minutes=2)
LINE_CACHE_SECONDS = 3600
# The forming bar is re-fetched from the provider at most this often per series; charts
# move it with the live quote stream in between. Concurrent identical fetches share one call.
TAIL_CACHE_SECONDS = 5.0
MAX_LIMIT = 2000


class NoSource(Exception):
    """No ready adapter serves this instrument (yet)."""

    def __init__(self, reason: str, *, mapped: list[str], proxies: list[str]) -> None:
        super().__init__(reason)
        self.reason, self.mapped, self.proxies = reason, mapped, proxies


class AllSourcesFailed(Exception):
    def __init__(self, attempts: list[dict[str, str]]) -> None:
        super().__init__("every source failed")
        self.attempts = attempts


@dataclass
class ChartData:
    symbol: str
    timeframe: Timeframe
    kind: str  # candles | line
    provenance: Provenance
    candles: list[Candle] = field(default_factory=list)
    points: list[Any] = field(default_factory=list)
    gaps: list[tuple[datetime, datetime]] = field(default_factory=list)
    derived_from: Timeframe | None = None
    notes: list[str] = field(default_factory=list)
    attempts: list[dict[str, str]] = field(default_factory=list)
    cached_bars: int = 0
    fetched_ranges: list[tuple[datetime, datetime]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        p = self.provenance
        return {
            "symbol": self.symbol, "timeframe": self.timeframe.value, "kind": self.kind,
            "source": p.source,
            "provenance": {"source": p.source, "feed_class": p.feed_class.value,
                           "delay_seconds": p.delay_seconds, "as_of": p.as_of.isoformat(),
                           "note": p.note},
            "derived_from": self.derived_from.value if self.derived_from else None,
            "candles": [{"t": int(c.ts.timestamp()), "o": str(c.open), "h": str(c.high),
                         "l": str(c.low), "c": str(c.close),
                         "v": None if c.volume is None else str(c.volume),
                         "complete": c.complete} for c in self.candles],
            "points": [{"t": int(pt.ts.timestamp()), "v": str(pt.value)} for pt in self.points],
            "gaps": [[a.isoformat(), b.isoformat()] for a, b in self.gaps],
            "notes": self.notes, "attempts": self.attempts,
            "cache": {"cached_bars": self.cached_bars,
                      "fetched_ranges": [[a.isoformat(), b.isoformat()]
                                         for a, b in self.fetched_ranges]},
        }


def missing_ranges(want: tuple[datetime, datetime],
                   covered: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Parts of ``want`` not inside any ``covered`` interval (pure)."""
    lo, hi = want
    out: list[tuple[datetime, datetime]] = []
    cursor = lo
    for a, b in sorted(covered):
        if b <= cursor or a >= hi:
            continue
        if a > cursor:
            out.append((cursor, min(a, hi)))
        cursor = max(cursor, b)
        if cursor >= hi:
            break
    if cursor < hi:
        out.append((cursor, hi))
    return out


def find_gaps(candles: list[Candle], tf: Timeframe) -> list[tuple[datetime, datetime]]:
    """Ranges with no bar between consecutive bars (for 24/7 markets)."""
    gaps = []
    for prev, cur in zip(candles, candles[1:], strict=False):
        expected = prev.ts + tf.duration
        if tf is Timeframe.W1:
            expected = bucket_start(prev.ts + timedelta(days=7), tf)
        if cur.ts > expected:
            gaps.append((expected, cur.ts))
    return gaps


class CandleService:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], redis: Redis | None,
                 providers: dict[str, MarketDataProvider], *,
                 tail_cache_seconds: float = TAIL_CACHE_SECONDS) -> None:
        self.sm, self.redis, self.providers = sessionmaker, redis, providers
        self.tail_cache_seconds = tail_cache_seconds
        self._tails: dict[tuple[str, str, str, datetime], tuple[float, CandleSeries]] = {}
        self._inflight: dict[tuple[str, str, str, datetime], asyncio.Task[CandleSeries]] = {}

    async def _tail(self, pid: str, prov: MarketDataProvider, psym: str, native: Timeframe,
                    a: datetime, b: datetime) -> tuple[CandleSeries, bool]:
        """Live-tail fetch with a short cache and single-flight. Returns (series, from_cache).
        A cached series keeps its own provenance timestamp, so the chart shows its true age."""
        key = (pid, psym, native.value, a)
        hit = self._tails.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1], True
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(prov.get_candles(psym, native, a, b))
            self._inflight[key] = task
            try:
                series = await task
            finally:
                self._inflight.pop(key, None)
            if self.tail_cache_seconds > 0:
                now = time.monotonic()
                self._tails = {k: v for k, v in self._tails.items() if v[0] > now}
                self._tails[key] = (now + self.tail_cache_seconds, series)
            return series, False
        return await asyncio.shield(task), True

    # ------------------------------------------------------------------ selection
    def sources_for(self, inst: Instrument) -> list[tuple[str, str]]:
        mapped = {p.provider: p.provider_symbol for p in inst.provider_symbols}
        ready = [(pid, mapped[pid]) for pid in SOURCE_PREFERENCE
                 if pid in mapped and pid in self.providers]
        ready += [(pid, sym) for pid, sym in mapped.items()
                  if pid in self.providers and pid not in SOURCE_PREFERENCE]
        return ready

    async def get(self, symbol: str, tf: Timeframe, limit: int, *,
                  now: datetime | None = None) -> ChartData:
        now = now or datetime.now(UTC)
        limit = max(1, min(limit, MAX_LIMIT))
        async with self.sm() as db:
            inst = await db.scalar(select(Instrument).where(Instrument.symbol == symbol))
        if inst is None:
            raise KeyError(symbol)
        sources = self.sources_for(inst)
        if not sources:
            mapped = sorted(p.provider for p in inst.provider_symbols)
            reason = ("No connected data source serves this instrument yet."
                      if mapped else "No free data source is mapped to this instrument.")
            raise NoSource(reason, mapped=mapped, proxies=list(inst.proxies or []))

        attempts: list[dict[str, str]] = []
        for pid, psym in sources:
            prov = self.providers[pid]
            try:
                if prov.line_series:
                    data = await self._line(inst, prov, psym, tf, limit, now)
                else:
                    data = await self._candles(inst, prov, pid, psym, tf, limit, now)
            except (ProviderError, CapabilityNotAvailable, httpx.HTTPError) as exc:
                msg = str(exc) if not isinstance(exc, httpx.HTTPError) else type(exc).__name__
                log.warning("candles %s %s via %s failed: %s", symbol, tf, pid, msg)
                attempts.append({"source": pid, "error": msg})
                continue
            if attempts:
                data.notes.insert(0, "Primary source unavailable ("
                                  + "; ".join(a["error"] for a in attempts)
                                  + f"). Served from {pid}.")
            data.attempts = attempts
            return data
        raise AllSourcesFailed(attempts)

    # ------------------------------------------------------------------ candles
    async def _candles(self, inst: Instrument, prov: MarketDataProvider, pid: str, psym: str,
                       tf: Timeframe, limit: int, now: datetime) -> ChartData:
        native = plan_source_timeframe(tf, prov.native_timeframes)
        if native is None:
            raise CapabilityNotAvailable(f"{pid}: cannot serve {tf.value}")
        start = bucket_start(now, tf) - (limit - 1) * tf.duration
        if tf is Timeframe.W1:
            start = bucket_start(start, tf)
        cutoff = max(start, bucket_start(now - FINALISE_GRACE, native))
        notes: list[str] = []

        async with self.sm() as db:
            covered = (await db.execute(
                select(CandleFetch.range_start, CandleFetch.range_end).where(
                    CandleFetch.instrument_id == inst.id, CandleFetch.timeframe == native.value,
                    CandleFetch.source == pid, CandleFetch.range_end > start,
                    CandleFetch.range_start < cutoff))).all()
        holes = missing_ranges((start, cutoff), [(a, b) for a, b in covered])
        # Merge the newest hole with the live tail: one request instead of two.
        tail_from = cutoff
        if holes and holes[-1][1] >= cutoff:
            tail_from = holes.pop()[0]
        fetched: list[tuple[datetime, datetime]] = []
        live_tail: list[Candle] = []
        provenance: Provenance | None = None

        for a, b in [*holes, (tail_from, now + native.duration)]:
            shared = False
            if a == cutoff:  # pure live tail (no history hole merged in): cache-eligible
                series, shared = await self._tail(pid, prov, psym, native, a, b)
            else:
                series = await prov.get_candles(psym, native, a, b)
            provenance = series.provenance
            closed = [c for c in series.candles if c.complete and c.ts + native.duration <= cutoff]
            if not shared:  # a shared result was stored by the call that fetched it
                await self._store(inst.id, native, pid, series.provenance, closed)
            log_end = min(b, cutoff)
            if log_end > a:
                await self._log_fetch(inst.id, native, pid, a, log_end)
                fetched.append((a, log_end))
            live_tail.extend(c for c in series.candles if c.ts >= cutoff)

        async with self.sm() as db:
            rows = (await db.scalars(select(CandleRow).where(and_(
                CandleRow.instrument_id == inst.id, CandleRow.timeframe == native.value,
                CandleRow.source == pid, CandleRow.ts >= start, CandleRow.ts < cutoff,
            )).order_by(CandleRow.ts))).all()
        stored = [Candle(ts=r.ts, open=r.open, high=r.high, low=r.low, close=r.close,
                         volume=r.volume, complete=True) for r in rows]
        bars = stored + sorted({c.ts: c for c in live_tail}.values(), key=lambda c: c.ts)
        if native is not tf:
            bars = aggregate_candles(bars, tf, now=now)
            notes.append(f"{tf.value} bars built from {native.value} bars of the same source.")
        bars = bars[-limit:]

        needed_source_bars = limit * max(1, int(tf.duration / native.duration))
        if prov.history_limit_bars and needed_source_bars > prov.history_limit_bars:
            notes.append(f"{prov.descriptor.name} returns at most the latest "
                         f"{prov.history_limit_bars} {native.value} bars; older history is "
                         "missing from this source.")
        gaps: list[tuple[datetime, datetime]] = []
        if inst.asset_class == AssetClass.CRYPTO.value:
            gaps = find_gaps(bars, tf)
            if gaps:
                notes.append(f"{len(gaps)} gap(s): the source reported no bars there "
                             "(no trades or an outage). Gaps are not filled.")
        assert provenance is not None  # the tail fetch always runs
        return ChartData(symbol=inst.symbol, timeframe=tf, kind="candles", provenance=provenance,
                         candles=bars, gaps=gaps, derived_from=native if native is not tf else None,
                         notes=notes, cached_bars=len(stored) - sum(
                             1 for c in stored if any(a <= c.ts < b for a, b in fetched)),
                         fetched_ranges=fetched)

    async def _store(self, instrument_id: int, tf: Timeframe, source: str,
                     prov: Provenance, candles: list[Candle]) -> None:
        if not candles:
            return
        rows = [{"instrument_id": instrument_id, "timeframe": tf.value, "source": source,
                 "ts": c.ts, "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                 "volume": c.volume, "feed_class": prov.feed_class.value,
                 "delay_seconds": prov.delay_seconds} for c in candles]
        async with self.sm() as db:
            for i in range(0, len(rows), 1000):
                stmt = insert(CandleRow).values(rows[i:i + 1000])
                stmt = stmt.on_conflict_do_update(
                    index_elements=["instrument_id", "timeframe", "source", "ts"],
                    set_={k: stmt.excluded[k] for k in
                          ("open", "high", "low", "close", "volume", "feed_class",
                           "delay_seconds")})
                await db.execute(stmt)
            await db.commit()

    async def _log_fetch(self, instrument_id: int, tf: Timeframe, source: str,
                         a: datetime, b: datetime) -> None:
        async with self.sm() as db:
            db.add(CandleFetch(instrument_id=instrument_id, timeframe=tf.value, source=source,
                               range_start=a, range_end=b))
            await db.commit()

    # ------------------------------------------------------------------ line series
    async def _line(self, inst: Instrument, prov: MarketDataProvider, psym: str,
                    tf: Timeframe, limit: int, now: datetime) -> ChartData:
        if tf not in prov.native_timeframes:
            raise CapabilityNotAvailable(
                f"{prov.descriptor.id}: only {', '.join(sorted(t.value for t in
                prov.native_timeframes))} available (daily closing values)")
        key = f"tv:line:{prov.descriptor.id}:{psym}:{tf.value}"
        series: LineSeries | None = None
        if self.redis is not None:
            raw = await self.redis.get(key)
            if raw:
                series = LineSeries.model_validate_json(raw)
        cached = series is not None
        if series is None:
            # Business days only: ask for ~1.6x calendar span to get `limit` observations.
            span = tf.duration * int(limit * 1.6 + 10)
            series = await prov.get_line_series(psym, tf, now - span, now)
            if self.redis is not None:
                await self.redis.set(key, series.model_dump_json(), ex=LINE_CACHE_SECONDS)
        notes = ["Single daily value per period (no open/high/low); drawn as a line."]
        if cached:
            notes.append("Served from a cache refreshed at most hourly.")
        return ChartData(symbol=inst.symbol, timeframe=tf, kind="line",
                         provenance=series.provenance, points=series.points[-limit:],
                         notes=notes)

