"""Timeframe bucketing and native-granularity planning (pure)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain import Timeframe

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MONDAY = datetime(1970, 1, 5, tzinfo=UTC)  # first Monday after the epoch


def bucket_start(ts: datetime, tf: Timeframe) -> datetime:
    """UTC-aligned bucket containing ``ts``: minutes/hours from midnight, days at 00:00,
    weeks starting Monday 00:00 UTC."""
    if tf is Timeframe.W1:
        weeks = (ts - _MONDAY) // timedelta(weeks=1)
        return _MONDAY + weeks * timedelta(weeks=1)
    step = tf.duration
    return _EPOCH + ((ts - _EPOCH) // step) * step


def divides(small: Timeframe, big: Timeframe) -> bool:
    if small is big:
        return True
    if big is Timeframe.W1:
        day = timedelta(days=1)
        return small.duration <= day and day % small.duration == timedelta(0)
    return big.duration % small.duration == timedelta(0)


def plan_source_timeframe(target: Timeframe, native: frozenset[Timeframe]) -> Timeframe | None:
    """Pick the native timeframe to fetch: the target itself, else the largest native
    timeframe that divides it (fewest bars to aggregate). None if impossible."""
    if target in native:
        return target
    candidates = [t for t in native if t.duration < target.duration and divides(t, target)]
    return max(candidates, key=lambda t: t.duration, default=None)
