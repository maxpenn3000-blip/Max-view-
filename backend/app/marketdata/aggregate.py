"""Build larger bars from smaller *real* bars. Never fills missing data."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from app.domain import Candle, Timeframe
from app.marketdata.timeframes import bucket_start


def aggregate_candles(
    candles: Iterable[Candle], target: Timeframe, *, now: datetime
) -> list[Candle]:
    """Group source bars into ``target`` buckets.

    * open = first bar's open, close = last bar's close, high/low = extremes.
    * volume = sum, or None if any source bar lacks volume.
    * A bucket is complete only if it has ended (bucket end <= now) and every source
      bar in it is complete. Empty buckets are simply absent (reported as gaps
      elsewhere), never synthesised.
    """
    out: list[Candle] = []
    group: list[Candle] = []
    current: datetime | None = None

    def flush() -> None:
        if not group:
            return
        start = bucket_start(group[0].ts, target)
        end = start + target.duration
        vols = [c.volume for c in group]
        out.append(Candle(
            ts=start, open=group[0].open, close=group[-1].close,
            high=max(c.high for c in group), low=min(c.low for c in group),
            volume=None if any(v is None for v in vols) else sum(vols),  # type: ignore[arg-type]
            complete=end <= now and all(c.complete for c in group),
        ))

    for c in sorted(candles, key=lambda c: c.ts):
        b = bucket_start(c.ts, target)
        if b != current:
            flush()
            group, current = [], b
        group.append(c)
    flush()
    return out
