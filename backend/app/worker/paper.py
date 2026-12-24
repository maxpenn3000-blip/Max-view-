"""Paper-trading duties of the worker (all executed through app.risk.engine):

* on every live quote for a watched symbol, cheaply pre-check whether a working order
  (stop-loss, take-profit, limit, stop, stop-limit) would act, or a trailing stop would
  move; only then take the account lock and let the risk engine execute it;
* refresh position marks every few seconds;
* every few seconds, run the account check: scheduled settings, session baseline, daily-loss
  lockout and the equity curve.

Symbols with open positions or working orders are streamed even when no browser is open, so
protective orders keep working (see ``QuoteHub.extra_symbols``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable

from app.domain import Quote
from app.risk.engine import RiskEngine, WatchList, snap_from_quote

log = logging.getLogger("traderview.paper")

MARK_SECONDS = 5.0


class PaperWatcher:
    def __init__(self, engine: RiskEngine, *, reload_seconds: float = 10.0,
                 check_seconds: float = 5.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.engine, self.clock = engine, clock
        self.reload_seconds, self.check_seconds = reload_seconds, check_seconds
        self.watch: WatchList | None = None
        self.reload = asyncio.Event()
        self.last_mark: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def symbols(self) -> set[str]:
        return self.watch.symbols() if self.watch else set()

    async def load(self) -> None:
        self.watch = await self.engine.watch_list()

    async def on_quote(self, symbol: str, quote: Quote) -> None:
        w = self.watch
        if w is None:
            return
        has_pos = symbol in w.position_symbols
        if symbol not in w.orders and not has_pos:
            return
        qs = snap_from_quote(symbol, quote)
        # A trailing stop's new best price is applied at once (and the in-memory copy
        # reloaded), so the pre-check below always compares against the stop in the database.
        hit = w.would_trigger(symbol, qs) or w.would_trail(symbol, qs)
        now = self.clock()
        mark_due = has_pos and now - self.last_mark.get(symbol, 0.0) >= MARK_SECONDS
        if not (hit or mark_due):
            return
        async with self._lock:
            self.last_mark[symbol] = now
            fills = await self.engine.on_quote(symbol, qs)
        if hit or fills:
            await self.load()  # orders changed (filled, armed or OCO-cancelled)

    async def run(self, stop: asyncio.Event) -> None:
        last_load = last_check = float("-inf")
        while not stop.is_set():
            now = self.clock()
            try:
                if self.reload.is_set() or now - last_load >= self.reload_seconds:
                    self.reload.clear()
                    await self.load()
                    last_load = now
                if now - last_check >= self.check_seconds:
                    async with self._lock:
                        await self.engine.check()
                    last_check = now
            except Exception:  # noqa: BLE001 - keep watching; the next cycle retries
                log.exception("paper watcher cycle failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.reload.wait(), timeout=1.0)
