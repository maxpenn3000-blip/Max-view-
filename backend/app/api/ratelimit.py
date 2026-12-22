"""Login rate limiting per client, with a global ceiling.

A single global bucket would let anyone on the network keep the owner locked out of their
own login by spending its attempts. Each client address gets its own bucket; a separate,
higher global ceiling bounds the CPU spent on password hashing during a distributed flood.

Client address: nginx resolves it (trusting only private-network proxy hops, e.g. Caddy on
a VPS) and passes it as X-Real-IP. The API trusts that header because it publishes no port:
only nginx and the worker can reach it (see docker-compose.yml).
"""

from __future__ import annotations

from collections import OrderedDict

from fastapi import Request

from app.marketdata.resilience import TokenBucket

MAX_TRACKED = 10_000


def client_ip(request: Request) -> str:
    return (request.headers.get("x-real-ip")
            or (request.client.host if request.client else "unknown"))


class LoginLimiter:
    def __init__(self, per_client_per_minute: int, global_per_minute: int) -> None:
        self.per_client = per_client_per_minute
        self.global_bucket = TokenBucket.per_minute(global_per_minute)
        self._clients: OrderedDict[str, TokenBucket] = OrderedDict()

    def try_acquire(self, client: str) -> bool:
        bucket = self._clients.get(client)
        if bucket is None:
            bucket = TokenBucket.per_minute(self.per_client)
            self._clients[client] = bucket
            if len(self._clients) > MAX_TRACKED:
                self._clients.popitem(last=False)
        else:
            self._clients.move_to_end(client)
        return bucket.try_acquire() and self.global_bucket.try_acquire()
