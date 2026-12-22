import random

import pytest

from app.marketdata.resilience import TokenBucket, backoff_delays


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_bucket_bursts_then_limits_then_refills():
    clock = Clock()
    b = TokenBucket.per_minute(5, clock=clock)
    assert all(b.try_acquire() for _ in range(5))
    assert not b.try_acquire()
    assert b.wait_time() == pytest.approx(12.0)
    clock.t = 12.0
    assert b.try_acquire()
    assert not b.try_acquire()


def test_bucket_never_exceeds_capacity():
    clock = Clock()
    b = TokenBucket(rate=1, capacity=3, clock=clock)
    clock.t = 1000
    assert sum(b.try_acquire() for _ in range(10)) == 3


async def test_acquire_waits_for_refill():
    b = TokenBucket(rate=50, capacity=1)
    await b.acquire()
    await b.acquire()  # needs ~20 ms refill; must not raise or spin forever


def test_invalid_buckets():
    with pytest.raises(ValueError):
        TokenBucket(rate=0, capacity=1)


def test_backoff_is_bounded_and_grows():
    gen = backoff_delays(base=1, cap=8, rng=random.Random(1))
    delays = [next(gen) for _ in range(50)]
    assert all(0 <= d <= 8 for d in delays)
    assert max(delays[:2]) <= 2  # first attempts stay small


# ---------------------------------------------------------------- live-tail cache (M7)
async def test_live_tail_fetch_is_coalesced_and_briefly_cached() -> None:
    """Load test finding: every candle request re-fetched the forming bar, so concurrent
    chart/analysis requests queued behind the provider's rate limit (p50 ~0.9 s)."""
    import asyncio
    from datetime import UTC, datetime, timedelta

    from app.domain import CandleSeries, FeedClass, Provenance, Timeframe
    from app.marketdata.service import CandleService

    calls = 0

    class Slow:
        async def get_candles(self, psym, tf, a, b):  # type: ignore[no-untyped-def]
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return CandleSeries(symbol=psym, timeframe=tf, candles=[], provenance=Provenance(
                source="t", feed_class=FeedClass.REALTIME, as_of=datetime.now(UTC)))

    svc = CandleService(None, None, {}, tail_cache_seconds=60)  # type: ignore[arg-type]
    a = datetime(2026, 12, 22, 19, 45, tzinfo=UTC)
    b = a + timedelta(minutes=30)
    results = await asyncio.gather(*(svc._tail("t", Slow(), "BTC-USD", Timeframe.M15, a, b)
                                     for _ in range(8)))
    assert calls == 1 and [r[1] for r in results].count(False) == 1  # one real fetch, 7 shared
    assert len({id(r[0]) for r in results}) == 1
    _, cached = await svc._tail("t", Slow(), "BTC-USD", Timeframe.M15, a, b)
    assert cached and calls == 1
    # a new bar (different tail start) or another series is never served from the cache
    await svc._tail("t", Slow(), "BTC-USD", Timeframe.M15, a + timedelta(minutes=15), b)
    await svc._tail("t", Slow(), "ETH-USD", Timeframe.M15, a, b)
    assert calls == 3
    nocache = CandleService(None, None, {}, tail_cache_seconds=0)  # type: ignore[arg-type]
    for _ in range(2):
        await nocache._tail("t", Slow(), "BTC-USD", Timeframe.M15, a, b)
    assert calls == 5


async def test_a_failed_tail_fetch_is_not_cached() -> None:
    import asyncio
    from datetime import UTC, datetime, timedelta

    import pytest

    from app.domain import Timeframe
    from app.marketdata.http import ProviderError
    from app.marketdata.service import CandleService

    calls = 0

    class Broken:
        async def get_candles(self, psym, tf, a, b):  # type: ignore[no-untyped-def]
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.01)
            raise ProviderError("t", "HTTP 503", status=503)

    svc = CandleService(None, None, {})  # type: ignore[arg-type]
    a = datetime(2026, 12, 22, 19, 45, tzinfo=UTC)
    outcomes = await asyncio.gather(*(svc._tail("t", Broken(), "X", Timeframe.M15, a,
                                                a + timedelta(hours=1)) for _ in range(3)),
                                    return_exceptions=True)
    assert all(isinstance(o, ProviderError) for o in outcomes) and calls == 1
    with pytest.raises(ProviderError):
        await svc._tail("t", Broken(), "X", Timeframe.M15, a, a + timedelta(hours=1))
    assert calls == 2  # the error was shared, not remembered
