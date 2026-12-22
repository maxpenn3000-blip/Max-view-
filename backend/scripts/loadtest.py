"""Load test against a running TraderView stack, using only real data.

    TV_URL=http://127.0.0.1:8080 TV_PASSWORD=... .venv/bin/python scripts/loadtest.py

1. WebSocket fan-out: opens the maximum number of sockets (16), all subscribed to the same
   live symbols, for --seconds. No synthetic events are published: it measures the real
   quote stream. Per event: how many sockets received it (loss), the spread between the
   first and last socket to receive it (fan-out skew), and receive time minus the quote's
   own timestamp (freshness, which includes the exchange and network). A 17th socket must
   be refused.
2. HTTP, over the read endpoints the UI polls: an interactive phase (--concurrency, default
   2, the burst a page load makes) and a stress phase at concurrency 8 (capacity).

Exits non-zero if a budget is missed. Budgets are in docs/PERFORMANCE.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime

import httpx
import websockets

BUDGET = {
    "ws_loss": 0,  # events missed by any socket
    "ws_skew_p95_ms": 100.0,
    "ws_freshness_p95_ms": 1500.0,  # exchange timestamp -> browser socket
    # interactive: a page load fires a few requests at once (concurrency 2)
    "http_p95_ms": 300.0,
    "http_errors": 0,
    # stress (concurrency 8): capacity must stay >= 10x the real UI demand, which is
    # ~3 req/s with several tabs open (4-pane charts poll candles 15 s, analysis 60 s,
    # account 10 s per pane); latency only needs to stay usable
    "stress_min_rps": 30.0,
    "stress_p95_ms": 1000.0,
}
SYMBOLS = ["BTC/USD", "ETH/USD", "SOL/USD"]
MAX_SOCKETS = 16


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


async def login(base: str, password: str) -> str:
    async with httpx.AsyncClient(base_url=base, timeout=10) as c:
        r = await c.post("/api/auth/login", json={"password": password})
        r.raise_for_status()
        return c.cookies["tv_session"]


async def ws_fanout(base: str, cookie: str, seconds: float) -> dict:
    url = base.replace("http", "ws", 1) + "/ws/events"
    headers = {"Cookie": f"tv_session={cookie}", "Origin": base}
    seen: dict[tuple[str, str], list[float]] = defaultdict(list)
    fresh: list[float] = []

    async def client(i: int, ready: asyncio.Event, go: asyncio.Event) -> int:
        n = 0
        async with websockets.connect(url, additional_headers=headers, max_size=2**20) as ws:
            await ws.recv()  # hello
            await ws.send(json.dumps({"op": "subscribe", "symbols": SYMBOLS}))
            ready.set()
            await go.wait()
            end = time.monotonic() + seconds
            while (left := end - time.monotonic()) > 0:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=left)
                except TimeoutError:
                    break
                now = time.time()
                ev = json.loads(raw)
                if ev.get("type") != "quote" or ev.get("symbol") not in SYMBOLS:
                    continue
                if ev.get("_replay"):
                    continue
                key = (ev["symbol"], ev["as_of"])
                seen[key].append(now)
                if i == 0:
                    fresh.append((now - datetime.fromisoformat(ev["as_of"]).timestamp()) * 1000)
                n += 1
        return n

    readies = [asyncio.Event() for _ in range(MAX_SOCKETS)]
    go = asyncio.Event()
    tasks = [asyncio.create_task(client(i, readies[i], go)) for i in range(MAX_SOCKETS)]
    await asyncio.wait_for(asyncio.gather(*(r.wait() for r in readies)), 20)
    # the gateway's cap: one more socket must be refused while all 16 are open
    refused = False
    try:
        async with websockets.connect(url, additional_headers=headers) as extra:
            await extra.recv()  # hello would mean it was accepted
            await asyncio.wait_for(extra.recv(), 2)
    except websockets.InvalidStatus as e:  # closed before accept: handshake rejected
        refused = e.response.status_code == 403
    except websockets.ConnectionClosed as e:
        refused = e.rcvd is not None and e.rcvd.code == 1013
    except TimeoutError:  # it was accepted and stayed open
        refused = False
    await asyncio.sleep(1.0)  # let subscribe replays (last known quotes) arrive and settle
    seen.clear()
    fresh.clear()
    go.set()
    counts = await asyncio.gather(*tasks)
    # events seen near the window edges may straddle a socket's start/stop: ignore the
    # first and last second when counting loss
    t0 = min((min(v) for v in seen.values()), default=0) + 1
    t1 = max((max(v) for v in seen.values()), default=0) - 1
    inner = {k: v for k, v in seen.items() if t0 <= min(v) <= t1}
    loss = sum(MAX_SOCKETS - len(v) for v in inner.values())
    skew = [(max(v) - min(v)) * 1000 for v in inner.values() if len(v) > 1]
    return {"sockets": MAX_SOCKETS, "events": len(inner), "deliveries": sum(counts),
            "loss": loss, "skew_p50_ms": pct(skew, 50), "skew_p95_ms": pct(skew, 95),
            "skew_max_ms": max(skew, default=float("nan")),
            "freshness_p50_ms": pct(fresh, 50), "freshness_p95_ms": pct(fresh, 95),
            "17th_socket_refused": refused}


async def http_load(base: str, cookie: str, total: int, concurrency: int) -> dict:
    paths = [
        "/api/paper/account",
        "/api/candles?symbol=BTC/USD&tf=15m&limit=500",
        "/api/candles?symbol=ETH/USD&tf=4h&limit=500",
        "/api/analysis?symbol=BTC/USD&tf=15m&limit=500",
        "/api/instruments",
        "/api/snapshots",
        "/api/journal",
        "/api/paper/orders?status=working",
        "/api/quotes/last?symbols=BTC/USD,ETH/USD,SOL/USD",
    ]
    lat: dict[str, list[float]] = defaultdict(list)
    errors: list[str] = []
    q: asyncio.Queue[str] = asyncio.Queue()
    for i in range(total):
        q.put_nowait(paths[i % len(paths)])
    async with httpx.AsyncClient(base_url=base, cookies={"tv_session": cookie},
                                 timeout=30) as c:
        for p in paths:  # warm caches once: the budget is for steady state
            await c.get(p)

        async def worker() -> None:
            while not q.empty():
                p = q.get_nowait()
                t = time.perf_counter()
                r = await c.get(p)
                lat[p].append((time.perf_counter() - t) * 1000)
                if r.status_code != 200:
                    errors.append(f"{p}: {r.status_code}")

        t0 = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        elapsed = time.perf_counter() - t0
    every = [x for v in lat.values() for x in v]
    return {"requests": total, "concurrency": concurrency, "rps": round(total / elapsed, 1),
            "p50_ms": pct(every, 50), "p95_ms": pct(every, 95), "p99_ms": pct(every, 99),
            "errors": len(errors), "error_samples": errors[:5],
            "per_endpoint_p95_ms": {p: round(pct(v, 95), 1) for p, v in lat.items()},
            "per_endpoint_p50_ms": {p: round(statistics.median(v), 1) for p, v in lat.items()}}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--requests", type=int, default=900)
    ap.add_argument("--concurrency", type=int, default=2)
    a = ap.parse_args()
    base = os.environ.get("TV_URL", "http://127.0.0.1:8080").rstrip("/")
    cookie = await login(base, os.environ["TV_PASSWORD"])
    ws = await ws_fanout(base, cookie, a.seconds)
    http = await http_load(base, cookie, a.requests, a.concurrency)
    stress = await http_load(base, cookie, a.requests, 8)
    print(json.dumps({"websocket": ws, "http": http, "stress": stress}, indent=2,
                     default=lambda x: round(x, 1)))
    checks = {
        "no WebSocket event lost": ws["loss"] <= BUDGET["ws_loss"] and ws["events"] > 0,
        f"fan-out skew p95 <= {BUDGET['ws_skew_p95_ms']} ms":
            ws["skew_p95_ms"] <= BUDGET["ws_skew_p95_ms"],
        f"freshness p95 <= {BUDGET['ws_freshness_p95_ms']} ms":
            ws["freshness_p95_ms"] <= BUDGET["ws_freshness_p95_ms"],
        "17th socket refused (cap)": ws["17th_socket_refused"],
        f"interactive HTTP p95 <= {BUDGET['http_p95_ms']} ms":
            http["p95_ms"] <= BUDGET["http_p95_ms"],
        "no HTTP errors": http["errors"] <= BUDGET["http_errors"],
        f"stress: >= {BUDGET['stress_min_rps']} req/s": stress["rps"] >= BUDGET["stress_min_rps"],
        f"stress: p95 <= {BUDGET['stress_p95_ms']} ms": stress["p95_ms"] <= BUDGET["stress_p95_ms"],
        "stress: no HTTP errors": stress["errors"] == 0,
    }
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
