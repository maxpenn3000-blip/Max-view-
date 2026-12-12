"""Shared resilience primitives for adapters: rate limiting and reconnect back-off."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Callable, Iterator


class TokenBucket:
    """Async token bucket. ``rate`` tokens per second, bursts up to ``capacity``."""

    def __init__(self, rate: float, capacity: float, *,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if rate <= 0 or capacity <= 0:
            raise ValueError("rate and capacity must be positive")
        self.rate, self.capacity, self._clock = rate, capacity, clock
        self._tokens = capacity
        self._last = clock()
        self._lock = asyncio.Lock()

    @classmethod
    def per_minute(cls, n: int, **kw: Callable[[], float]) -> TokenBucket:
        return cls(rate=n / 60.0, capacity=float(n), **kw)

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
        self._last = now

    def try_acquire(self, tokens: float = 1.0) -> bool:
        self._refill()
        if self._tokens >= tokens:
            self._tokens -= tokens
            return True
        return False

    def wait_time(self, tokens: float = 1.0) -> float:
        self._refill()
        return max(0.0, (tokens - self._tokens) / self.rate)

    async def acquire(self, tokens: float = 1.0) -> None:
        if tokens > self.capacity:
            raise ValueError("request exceeds bucket capacity")
        async with self._lock:
            while not self.try_acquire(tokens):  # noqa: ASYNC110 - waits for a timed refill
                await asyncio.sleep(self.wait_time(tokens))


def backoff_delays(base: float = 0.5, cap: float = 30.0, *,
                   rng: random.Random | None = None) -> Iterator[float]:
    """Infinite 'full jitter' exponential back-off delays for reconnect loops."""
    rng = rng or random.Random()  # noqa: S311 - jitter, not cryptography
    attempt = 0
    while True:
        yield rng.uniform(0, min(cap, base * 2**attempt))
        attempt += 1
