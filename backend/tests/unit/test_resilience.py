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
