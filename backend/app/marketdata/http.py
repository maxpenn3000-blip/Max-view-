"""Shared HTTP client for adapters: rate limiting, retries with back-off, clean errors."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.marketdata.resilience import TokenBucket, backoff_delays

log = logging.getLogger("traderview.marketdata")

RETRY_STATUS = {429, 500, 502, 503, 504}


class ProviderError(Exception):
    """A provider failed. Callers show this as missing data; they never substitute values."""

    def __init__(self, provider: str, message: str, *, status: int | None = None) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider, self.status = provider, status


class ProviderHTTP:
    def __init__(self, provider: str, base_url: str, *, limiter: TokenBucket,
                 headers: dict[str, str] | None = None, timeout: float = 15.0,
                 max_attempts: int = 3, transport: httpx.AsyncBaseTransport | None = None,
                 base_delay: float = 0.5) -> None:
        self.provider, self.limiter, self.max_attempts = provider, limiter, max_attempts
        self.base_delay = base_delay
        self._client = httpx.AsyncClient(base_url=base_url, headers=headers or {},
                                         timeout=timeout, transport=transport)

    async def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        r = await self._get(path, params)
        try:
            return r.json()
        except ValueError as exc:
            raise ProviderError(self.provider, "invalid JSON") from exc

    async def get_text(self, path: str, params: dict[str, Any] | None = None,
                       max_bytes: int = 5_000_000) -> str:
        r = await self._get(path, params)
        if len(r.content) > max_bytes:
            raise ProviderError(self.provider, f"response larger than {max_bytes} bytes")
        return r.text

    async def _get(self, path: str, params: dict[str, Any] | None) -> httpx.Response:
        delays = backoff_delays(base=self.base_delay, cap=8.0)
        for attempt in range(1, self.max_attempts + 1):
            await self.limiter.acquire()
            try:
                r = await self._client.get(path, params=params)
            except httpx.TransportError as exc:
                if attempt == self.max_attempts:
                    raise ProviderError(self.provider, f"network error: {type(exc).__name__}") \
                        from exc
                await asyncio.sleep(next(delays))
                continue
            if r.status_code in RETRY_STATUS and attempt < self.max_attempts:
                retry_after = r.headers.get("retry-after")
                wait = float(retry_after) if retry_after and retry_after.isdigit() \
                    else next(delays)
                log.info("%s %s -> %s, retrying in %.1fs", self.provider, path,
                         r.status_code, wait)
                await asyncio.sleep(min(wait, 30.0))
                continue
            if r.status_code >= 400:
                # Never echo the response body: some providers reflect credentials.
                raise ProviderError(self.provider, f"HTTP {r.status_code}", status=r.status_code)
            return r
        raise ProviderError(self.provider, "retries exhausted")

    async def aclose(self) -> None:
        await self._client.aclose()
