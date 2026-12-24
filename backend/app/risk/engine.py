"""Risk engine: the single gate in front of the paper broker.

Every mutation of the paper account goes through here, from the API (orders, closes,
modifications, settings) and from the worker (SL/TP/limit/stop triggers, daily-loss watch).
Each runs in one transaction holding the account row lock, so API and worker can never
interleave on the same account. Every decision, accepted or rejected, is written to the
append-only ``risk_events`` table with the full list of checks.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain import Quote
from app.execution import broker
from app.execution.broker import QuoteSnap
from app.execution.fills import (
    Arm,
    CostModel,
    Fill,
    OrderType,
    Touch,
    TrailKind,
    evaluate,
    expected_entry,
    opposite,
    q,
    touch,
    trail_level,
)
from app.persistence.models import (
    AccountSession,
    EquitySnapshot,
    Instrument,
    Lockout,
    PaperAccount,
    PaperFill,
    PaperOrder,
    PaperPosition,
    RiskEvent,
    RiskSettingsRow,
)
from app.realtime import CHANNEL_COMMANDS, CHANNEL_EVENTS, key_last_quote
from app.risk.rules import (
    AccountView,
    Check,
    OrderIntent,
    QuoteInfo,
    RiskSettings,
    accepted,
    checks_json,
    daily_loss_breached,
    first_failure,
    pct,
    pre_trade,
    quote_check,
    split_change,
    stop_side_ok,
    target_side_ok,
    usd,
)
from app.risk.session import session_bounds
from app.risk.sizing import SizeResult, size
from app.risk.specs import Spec, on_step, spec
from app.risk.valuation import fx_pair_for, fx_to_usd, pnl

log = logging.getLogger("traderview.risk")

MARK_EVERY = timedelta(seconds=5)
SNAPSHOT_EVERY = timedelta(seconds=60)


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


@dataclass(frozen=True)
class OrderRequest:
    symbol: str
    side: Literal["buy", "sell"]
    type: Literal["market", "limit", "stop", "stop_limit"]
    qty: Decimal
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    client_order_id: str | None = None
    detection_id: str | None = None
    note: str | None = None
    trail: Trail | None = None  # the stop-loss trails (stop_loss is then derived from it)


@dataclass(frozen=True)
class Trail:
    kind: TrailKind
    value: Decimal

    def describe(self) -> str:
        return f"{self.value}%" if self.kind == "percent" else f"{self.value}"


#: A trailing stop's moves are written to the risk log at most this often per order. The
#: order row always holds the current stop and best price, and each fill records both.
TRAIL_LOG_EVERY = timedelta(seconds=60)


@dataclass
class Result:
    ok: bool
    message: str
    checks: list[Check] = field(default_factory=list)
    order: PaperOrder | None = None
    position: PaperPosition | None = None
    duplicate: bool = False


@dataclass(frozen=True)
class PositionValue:
    position: PaperPosition
    symbol: str
    asset_class: str
    mark: Decimal
    mark_at: datetime
    mark_source: str
    stale: bool
    fx: Decimal
    fx_basis: Literal["live", "entry"]
    unrealized: Decimal
    notional: Decimal


@dataclass(frozen=True)
class Valuation:
    cash: Decimal
    unrealized: Decimal
    equity: Decimal
    positions: list[PositionValue]
    exposure: dict[str, Decimal]
    open_count: int
    working_entries: int
    stale: list[str]
    note: str | None


@dataclass(frozen=True)
class WatchOrder:
    id: uuid.UUID
    side: Literal["buy", "sell"]
    type: Literal["market", "limit", "stop", "stop_limit"]
    role: str
    limit: Decimal | None
    stop: Decimal | None
    armed: bool
    trail_ref: Decimal | None = None  # set on trailing stop-losses


@dataclass(frozen=True)
class WatchList:
    orders: dict[str, list[WatchOrder]]  # symbol -> working orders
    position_symbols: set[str]
    fx_symbols: set[str]  # conversion pairs needed to value non-USD positions and orders
    cost: CostModel
    settings: RiskSettings

    def symbols(self) -> set[str]:
        return set(self.orders) | self.position_symbols | self.fx_symbols

    def would_trigger(self, symbol: str, qs: QuoteSnap) -> bool:
        """Cheap in-memory pre-check so the worker only takes the account lock when a
        working order would actually fill or arm on this quote."""
        t = touch(qs.bid, qs.ask, qs.last, self.settings.model_spread_bps)
        if t is None:
            return False
        return any(evaluate(o.side, o.type, t, self.cost, limit=o.limit, stop=o.stop,
                            armed=o.armed) is not None
                   for o in self.orders.get(symbol, []) if o.type != "market")

    def would_trail(self, symbol: str, qs: QuoteSnap) -> bool:
        """A trailing stop for ``symbol`` sees a new best exit price on this quote."""
        t = touch(qs.bid, qs.ask, qs.last, self.settings.model_spread_bps)
        if t is None:
            return False
        return any((t.bid > o.trail_ref) if o.side == "sell" else (t.ask < o.trail_ref)
                   for o in self.orders.get(symbol, []) if o.trail_ref is not None)


def snap_from_quote(symbol: str, quote: Quote) -> QuoteSnap:
    p = quote.provenance
    return QuoteSnap(symbol=symbol, bid=quote.bid, ask=quote.ask, last=quote.last,
                     source=p.source, feed_class=p.feed_class.value,
                     delay_seconds=p.delay_seconds, as_of=p.as_of)


def _d(v: Any) -> Decimal | None:
    if v is None:
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def parse_quote(raw: str | None) -> QuoteSnap | None:
    """A quote event as the worker stores it in Redis (see app.worker.quotes.quote_event)."""
    if not raw:
        return None
    try:
        ev = json.loads(raw)
        as_of = datetime.fromisoformat(ev["as_of"])
        if as_of.tzinfo is None:
            return None
        return QuoteSnap(symbol=str(ev["symbol"]), bid=_d(ev.get("bid")), ask=_d(ev.get("ask")),
                         last=_d(ev.get("last")), source=str(ev["source"]),
                         feed_class=str(ev["feed_class"]),
                         delay_seconds=int(ev.get("delay_seconds") or 0), as_of=as_of)
    except (KeyError, ValueError, TypeError):
        return None


def quote_info(qs: QuoteSnap | None, now: datetime) -> QuoteInfo | None:
    if qs is None:
        return None
    return QuoteInfo(qs.feed_class, max(0.0, (now - qs.as_of).total_seconds()),
                     qs.delay_seconds, qs.source)


def cost_model(s: RiskSettings) -> CostModel:
    return CostModel(s.slippage_bps, s.model_spread_bps, s.fee_bps)


def _touch(qs: QuoteSnap | None, s: RiskSettings) -> Touch | None:
    return None if qs is None else touch(qs.bid, qs.ask, qs.last, s.model_spread_bps)


def mids(quotes: dict[str, QuoteSnap]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for sym, qs in quotes.items():
        t = touch(qs.bid, qs.ask, qs.last, Decimal(0))
        if t is not None:
            out[sym] = q((t.bid + t.ask) / 2)
    return out


def _settings_json(s: RiskSettings) -> dict[str, Any]:
    return json.loads(s.model_dump_json())


class RiskEngine:
    def __init__(self, sm: async_sessionmaker[AsyncSession], redis: Redis, *,
                 starting_balance: Decimal = Decimal(100_000),
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.sm, self.redis, self.clock = sm, redis, clock
        self.starting_balance = starting_balance
        # order id -> (when last logged, stop at that time, moves since)
        self._trail_log: dict[uuid.UUID, tuple[datetime, Decimal, int]] = {}

    # ------------------------------------------------------------------ plumbing
    async def ensure_account(self) -> None:
        """Create the paper account on first use (any page may be the first one opened)."""
        await self._ensure_account()

    async def _ensure_account(self) -> None:
        async with self.sm() as db:
            if await db.scalar(select(PaperAccount.id).where(PaperAccount.status == "active")):
                return
            bal = self.starting_balance
            acct_id = await db.scalar(
                insert(PaperAccount).values(name="Paper account", currency="USD",
                                            starting_balance=bal, cash=bal, status="active")
                .on_conflict_do_nothing(index_elements=["status"],
                                        index_where=text("status = 'active'"))
                .returning(PaperAccount.id))
            if acct_id is not None:
                db.add(RiskSettingsRow(account_id=acct_id,
                                       values=_settings_json(RiskSettings())))
                db.add(EquitySnapshot(account_id=acct_id, ts=self.clock(), equity=bal,
                                      cash=bal, unrealized=Decimal(0)))
                db.add(RiskEvent(account_id=acct_id, kind="account.created", accepted=True,
                                 message=f"Paper account opened with {usd(bal)}",
                                 detail={"starting_balance": str(bal)}))
            await db.commit()

    async def _account(self, db: AsyncSession, *, lock: bool = True) -> PaperAccount:
        stmt = select(PaperAccount).where(PaperAccount.status == "active")
        acct = await db.scalar(stmt.with_for_update() if lock else stmt)
        if acct is None:
            raise Conflict("no active paper account")
        return acct

    async def _settings(self, db: AsyncSession, acct: PaperAccount, now: datetime, *,
                        apply_pending: bool) -> tuple[RiskSettings, RiskSettingsRow]:
        row = await db.get(RiskSettingsRow, acct.id)
        if row is None:
            row = RiskSettingsRow(account_id=acct.id, values=_settings_json(RiskSettings()))
            db.add(row)
        s = RiskSettings.model_validate(row.values)
        if row.pending and row.pending_from is not None and now >= row.pending_from:
            merged = RiskSettings.model_validate({**row.values, **row.pending})
            if apply_pending:
                applied = sorted(row.pending)
                row.values, row.pending, row.pending_from = _settings_json(merged), None, None
                self._event(db, acct, "settings.applied", True,
                            f"Scheduled settings took effect: {', '.join(applied)}",
                            detail={"applied": applied})
            s = merged
        return s, row

    def _event(self, db: AsyncSession, acct: PaperAccount, kind: str, ok: bool | None,
               message: str, *, symbol: str | None = None, order_id: uuid.UUID | None = None,
               checks: list[Check] | None = None, detail: dict[str, Any] | None = None) -> None:
        db.add(RiskEvent(account_id=acct.id, ts=self.clock(), kind=kind, accepted=ok,
                         symbol=symbol, order_id=order_id, message=message,
                         checks=checks_json(checks or []), detail=detail or {}))

    async def _publish(self, reason: str) -> None:
        await self.redis.publish(CHANNEL_EVENTS, json.dumps({"type": "paper.updated",
                                                             "reason": reason}))
        await self.redis.publish(CHANNEL_COMMANDS, json.dumps({"type": "paper.changed"}))

    async def quotes(self, symbols: Iterable[str]) -> dict[str, QuoteSnap]:
        syms = sorted(set(symbols))
        if not syms:
            return {}
        raw = await self.redis.mget([key_last_quote(s) for s in syms])
        out: dict[str, QuoteSnap] = {}
        for sym, r in zip(syms, raw, strict=True):
            qs = parse_quote(r)
            if qs is not None:
                out[sym] = qs
        return out

    async def _instrument(self, db: AsyncSession, symbol: str) -> Instrument:
        inst = await db.scalar(select(Instrument).where(Instrument.symbol == symbol,
                                                        Instrument.active))
        if inst is None:
            raise NotFound(f"unknown instrument {symbol}")
        return inst

    @staticmethod
    def _spec(inst: Instrument) -> Spec:
        return spec(inst.symbol, inst.asset_class, inst.currency)

    # ------------------------------------------------------------------ valuation
    async def _valuation(self, db: AsyncSession, acct: PaperAccount, s: RiskSettings,
                         now: datetime, *, extra: Iterable[tuple[str, str]] = ()
                         ) -> tuple[Valuation, dict[str, QuoteSnap]]:
        positions = list((await db.scalars(select(PaperPosition).where(
            PaperPosition.account_id == acct.id, PaperPosition.status == "open"))).all())
        entries = list((await db.scalars(select(PaperOrder).where(
            PaperOrder.account_id == acct.id, PaperOrder.status == "working",
            PaperOrder.role == "entry"))).all())
        wanted: set[str] = set()
        currencies: set[str] = set()
        for p in positions:
            wanted.add(p.instrument.symbol)
            currencies.add(p.currency)
        for o in entries:
            currencies.add(o.instrument.currency)
        for sym, ccy in extra:
            wanted.add(sym)
            currencies.add(ccy)
        for c in currencies - {"USD", "%"}:
            wanted.update(fx_pair_for(c))
        quotes = await self.quotes(wanted)
        m = mids(quotes)

        values: list[PositionValue] = []
        exposure: dict[str, Decimal] = {}
        stale: list[str] = []
        for p in positions:
            sym = p.instrument.symbol
            qs = quotes.get(sym)
            t = _touch(qs, s)
            if qs is not None and t is not None:
                mark = t.bid if p.side == "long" else t.ask
                mark_at, src = qs.as_of, qs.source
                info = quote_info(qs, now)
                is_stale = info is None or not quote_check(info, s).passed
            else:
                mark, mark_at, src, is_stale = p.mark_price, p.mark_at, p.mark_source, True
            live_fx = fx_to_usd(p.currency, m)
            fx, basis = (live_fx, "live") if live_fx is not None else (p.fx_entry, "entry")
            unreal = pnl(p.side, p.qty, p.entry_price, mark, p.multiplier, fx)
            notional = q(p.qty * mark * p.multiplier * fx)
            exposure[p.instrument.asset_class] = (
                exposure.get(p.instrument.asset_class, Decimal(0)) + notional)
            if is_stale:
                stale.append(sym)
            values.append(PositionValue(p, sym, p.instrument.asset_class, mark, mark_at, src,
                                        is_stale, fx, basis, unreal, notional))
        unconverted = 0
        for o in entries:
            fx = fx_to_usd(o.instrument.currency, m)
            px = o.limit_price or o.stop_price
            if fx is None or px is None:
                unconverted += 1
                continue
            sp = self._spec(o.instrument)
            exposure[o.instrument.asset_class] = (exposure.get(o.instrument.asset_class,
                                                               Decimal(0))
                                                  + q(o.qty * px * sp.multiplier * fx))
        unreal_total = q(sum((v.unrealized for v in values), Decimal(0)))
        notes = []
        if stale:
            notes.append(f"marked at the last known price for {', '.join(sorted(set(stale)))}")
        if unconverted:
            notes.append(f"{unconverted} working order(s) could not be converted to USD")
        return Valuation(cash=q(acct.cash), unrealized=unreal_total,
                         equity=q(acct.cash + unreal_total), positions=values,
                         exposure=exposure, open_count=len(positions) + len(entries),
                         working_entries=len(entries), stale=sorted(set(stale)),
                         note="; ".join(notes) or None), quotes

    async def _session(self, db: AsyncSession, acct: PaperAccount, s: RiskSettings,
                       now: datetime, equity: Decimal) -> tuple[datetime, datetime, Decimal]:
        start, end = session_bounds(now, s.session_reset, s.session_timezone)
        row = await db.get(AccountSession, (acct.id, start))
        if row is None:
            await db.execute(insert(AccountSession).values(
                account_id=acct.id, session_start=start, start_equity=equity)
                .on_conflict_do_nothing())
            row = await db.get(AccountSession, (acct.id, start))
            assert row is not None  # noqa: S101
        return start, end, row.start_equity

    async def _active_lockout(self, db: AsyncSession, acct: PaperAccount,
                              now: datetime) -> Lockout | None:
        return await db.scalar(select(Lockout).where(Lockout.account_id == acct.id,
                                                     Lockout.until > now)
                               .order_by(Lockout.until.desc()).limit(1))

    async def _cancel_entries(self, db: AsyncSession, acct: PaperAccount, reason: str,
                              now: datetime) -> int:
        orders = (await db.scalars(select(PaperOrder).where(
            PaperOrder.account_id == acct.id, PaperOrder.status == "working",
            PaperOrder.role == "entry"))).all()
        for o in orders:
            broker.cancel(o, reason, now)
        return len(orders)

    async def _enforce_daily_loss(self, db: AsyncSession, acct: PaperAccount, s: RiskSettings,
                                  val: Valuation, start_equity: Decimal, end: datetime,
                                  now: datetime) -> Lockout | None:
        existing = await self._active_lockout(db, acct, now)
        if existing is not None or not daily_loss_breached(start_equity, val.equity, s):
            return existing
        loss = start_equity - val.equity
        lo = Lockout(account_id=acct.id, reason="daily_loss", created_at=now, until=end,
                     message=f"Session loss {usd(loss)} reached the "
                             f"{pct(s.max_daily_loss_pct)} daily limit. New positions are "
                             f"blocked until the session resets.")
        db.add(lo)
        n = await self._cancel_entries(db, acct, "daily-loss lockout", now)
        self._event(db, acct, "lockout.created", True, lo.message, detail={
            "reason": "daily_loss", "until": end.isoformat(), "loss": str(loss),
            "session_start_equity": str(start_equity), "equity": str(val.equity),
            "valuation_note": val.note, "cancelled_entry_orders": n})
        await db.flush()
        return lo

    async def _snapshot(self, db: AsyncSession, acct: PaperAccount, val: Valuation,
                        now: datetime, *, force: bool = False) -> None:
        last = await db.scalar(select(EquitySnapshot).where(
            EquitySnapshot.account_id == acct.id).order_by(EquitySnapshot.ts.desc()).limit(1))
        due = last is None or now - last.ts >= SNAPSHOT_EVERY
        changed = last is None or last.equity != val.equity
        if force or (changed and (due or not val.positions)):
            await db.execute(insert(EquitySnapshot).values(
                account_id=acct.id, ts=now, equity=val.equity, cash=val.cash,
                unrealized=val.unrealized, stale_marks=len(val.stale))
                .on_conflict_do_nothing())

    # ------------------------------------------------------------------ orders (API)
    async def submit(self, req: OrderRequest) -> Result:
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            if req.client_order_id:
                dup = await db.scalar(select(PaperOrder).where(
                    PaperOrder.account_id == acct.id,
                    PaperOrder.client_order_id == req.client_order_id))
                if dup is not None:
                    return Result(dup.status != "rejected",
                                  "Duplicate submission: this is the original order",
                                  order=dup, duplicate=True)
            inst = await self._instrument(db, req.symbol)
            sp = self._spec(inst)
            s, _ = await self._settings(db, acct, now, apply_pending=True)
            val, quotes = await self._valuation(db, acct, s, now,
                                                extra=[(inst.symbol, sp.currency)])
            _, end, start_eq = await self._session(db, acct, s, now, val.equity)
            lockout = await self._enforce_daily_loss(db, acct, s, val, start_eq, end, now)
            qs = quotes.get(inst.symbol)
            t = _touch(qs, s)
            qi = quote_info(qs, now)

            # Measured from where the fill is expected to land (incl. slippage), so a
            # take-profit can't sit inside the entry fill and the risk isn't understated.
            entry = expected_entry(req.side, req.type, t, cost_model(s),
                                   limit=req.limit_price, stop=req.stop_price)
            stop_loss = req.stop_loss
            trail_bad: Check | None = None
            if req.trail is not None and entry is not None:
                # Checked exactly like a fixed stop at the trail distance from the expected
                # fill; after the fill the stop only tightens.
                stop_loss = trail_level(opposite(req.side), entry, req.trail.kind,
                                        req.trail.value)
                if stop_loss <= 0:
                    trail_bad = Check("trailing_stop", False,
                                      "The trail distance is larger than the price",
                                      req.trail.describe(), str(entry))
                    stop_loss = None
            if entry is None:
                checks = [Check("not_locked_out", lockout is None,
                                f"Locked out: {lockout.message}" if lockout else
                                "No active lockout"),
                          quote_check(qi, s)]
            else:
                fx = fx_to_usd(sp.currency, mids(quotes))
                intent = OrderIntent(
                    asset_class=inst.asset_class, side=req.side, qty=req.qty, entry=entry,
                    stop_loss=stop_loss, take_profit=req.take_profit,
                    multiplier=sp.multiplier, qty_step=sp.qty_step, fx=fx,
                    tradable=sp.tradable, untradable_reason=sp.reason)
                view = AccountView(equity=val.equity, session_start_equity=start_eq,
                                   open_count=val.open_count, exposure=val.exposure,
                                   lockout=lockout.message if lockout else None,
                                   valuation_note=val.note)
                checks = pre_trade(intent, view, s, qi)
                if req.trail is not None:
                    checks.insert(0, trail_bad or Check(
                        "trailing_stop", True,
                        f"Trailing stop {req.trail.describe()} behind the best price; starts "
                        f"at {stop_loss} from the expected fill and only tightens",
                        req.trail.describe(), str(entry)))
            ok = accepted(checks)
            order = PaperOrder(
                id=uuid.uuid4(), account_id=acct.id, instrument_id=inst.id, instrument=inst,
                client_order_id=req.client_order_id, side=req.side, type=req.type, role="entry",
                qty=req.qty, limit_price=req.limit_price, stop_price=req.stop_price,
                sl_price=stop_loss, tp_price=req.take_profit,
                trail_kind=req.trail.kind if req.trail else None,
                trail_value=req.trail.value if req.trail else None,
                status="working" if ok else "rejected", reason=first_failure(checks),
                detection_id=req.detection_id, note=req.note, created_at=now, updated_at=now)
            db.add(order)
            await db.flush()
            quote_detail = None if qs is None else {
                "bid": str(qs.bid), "ask": str(qs.ask), "last": str(qs.last),
                "source": qs.source, "feed_class": qs.feed_class, "as_of": qs.as_of.isoformat()}
            self._event(db, acct, "order.submitted" if ok else "order.rejected", ok,
                        "Order accepted" if ok else f"Order rejected: {order.reason}",
                        symbol=inst.symbol, order_id=order.id, checks=checks, detail={
                            "side": req.side, "type": req.type, "qty": str(req.qty),
                            "limit": str(req.limit_price), "stop": str(req.stop_price),
                            "stop_loss": str(stop_loss), "take_profit": str(req.take_profit),
                            "trail": None if req.trail is None else {
                                "kind": req.trail.kind, "value": str(req.trail.value)},
                            "equity": str(val.equity), "quote": quote_detail,
                            "detection_id": req.detection_id})
            position = None
            message = "Order accepted" if ok else f"Rejected: {order.reason}"
            if ok and t is not None and qs is not None:
                position = await self._try_entry(db, acct, order, inst, sp, s, t, qs, quotes,
                                                 now)
                if position is not None:
                    message = f"Filled {order.qty} {inst.symbol} at {position.entry_price}"
                    v2, _ = await self._valuation(db, acct, s, now)
                    await self._snapshot(db, acct, v2, now, force=True)
                elif order.status == "working":
                    message = "Order working" + (" (stop armed)" if order.armed else "")
            await db.commit()
        await self._publish("order")
        return Result(ok, message, checks, order, position)

    async def _try_entry(self, db: AsyncSession, acct: PaperAccount, order: PaperOrder,
                         inst: Instrument, sp: Spec, s: RiskSettings, t: Touch,
                         qs: QuoteSnap, quotes: dict[str, QuoteSnap],
                         now: datetime) -> PaperPosition | None:
        res = evaluate(order.side, order.type, t, cost_model(s),  # type: ignore[arg-type]
                       limit=order.limit_price, stop=order.stop_price, armed=order.armed)
        if isinstance(res, Arm):
            order.armed, order.updated_at = True, now
            return None
        if not isinstance(res, Fill):
            return None
        fx = fx_to_usd(sp.currency, mids(quotes))
        if fx is None:
            return None  # stays working; the conversion quote may arrive later
        if res.armed:
            order.armed = True
        pos = await broker.open_position(db, acct, order, res, qs, multiplier=sp.multiplier,
                                         currency=sp.currency, fx=fx, cost=cost_model(s),
                                         now=now)
        pos.instrument = inst
        self._event(db, acct, "order.filled", True,
                    f"{order.side} {order.qty} {inst.symbol} filled at {res.price} "
                    f"({res.basis} {qs.feed_class} quote from {qs.source})",
                    symbol=inst.symbol, order_id=order.id,
                    detail={"price": str(res.price), "basis": res.basis,
                            "slippage_bps": str(res.slippage_bps), "position_id": str(pos.id)})
        return pos

    async def _open_position(self, db: AsyncSession, acct: PaperAccount,
                             position_id: uuid.UUID) -> PaperPosition:
        pos = await db.get(PaperPosition, position_id)
        if pos is None or pos.account_id != acct.id:
            raise NotFound("position not found")
        if pos.status != "open":
            raise Conflict("position is already closed")
        return pos

    async def close(self, position_id: uuid.UUID, qty: Decimal | None = None) -> Result:
        """Close all or part of a position at market. Never blocked by a lockout: reducing
        risk is always allowed. Needs a live quote, because the fill must be real."""
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            pos = await self._open_position(db, acct, position_id)
            sym = pos.instrument.symbol
            s, _ = await self._settings(db, acct, now, apply_pending=True)
            quotes = await self.quotes([sym, *fx_pair_for(pos.currency)])
            qs = quotes.get(sym)
            want = pos.qty if qty is None else qty
            step = self._spec(pos.instrument).qty_step
            checks = [quote_check(quote_info(qs, now), s),
                      Check("quantity", want <= pos.qty and on_step(want, step),
                            f"Close quantity must be a positive multiple of {step} and at "
                            f"most the open {pos.qty}", str(want), str(pos.qty))]
            t = _touch(qs, s)
            if not accepted(checks) or t is None or qs is None:
                self._event(db, acct, "position.close_rejected", False,
                            f"Close rejected: {first_failure(checks)}", symbol=sym,
                            checks=checks, detail={"position_id": str(pos.id)})
                await db.commit()
                return Result(False, f"Rejected: {first_failure(checks)}", checks,
                              position=pos)
            order = broker.close_order(pos, want, now)
            order.instrument = pos.instrument
            db.add(order)
            await db.flush()
            f = evaluate(order.side, "market", t, cost_model(s))  # type: ignore[arg-type]
            assert isinstance(f, Fill)  # noqa: S101 - market orders always fill on a touch
            fx = fx_to_usd(pos.currency, mids(quotes)) or pos.fx_entry
            realized = await broker.reduce_position(db, acct, order, pos, f, want, qs, fx=fx,
                                                    cost=cost_model(s), now=now)
            self._event(db, acct, "position.closed" if pos.status == "closed"
                        else "position.reduced", True,
                        f"Closed {want} {sym} at {f.price}: {usd(realized)} before fees",
                        symbol=sym, order_id=order.id, checks=checks,
                        detail={"position_id": str(pos.id), "price": str(f.price),
                                "realized": str(realized), "basis": f.basis})
            val, _ = await self._valuation(db, acct, s, now)
            await self._snapshot(db, acct, val, now, force=True)
            await db.commit()
        await self._publish("close")
        return Result(True, f"Closed {want} at {f.price}", checks, order, pos)

    async def modify(self, position_id: uuid.UUID, stop_loss: Decimal | None,
                     take_profit: Decimal | None, trail: Trail | None = None) -> Result:
        """Set the position's exits. With ``trail`` the stop-loss trails: it starts the trail
        distance from the current exit price (bid for a long, ask for a short) and is checked
        like any new stop. Re-sending the trail a stop already has keeps it where it is, so
        editing only the target never resets (and so loosens) a trailing stop."""
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            pos = await self._open_position(db, acct, position_id)
            sym = pos.instrument.symbol
            s, _ = await self._settings(db, acct, now, apply_pending=True)
            quotes = await self.quotes([sym, *fx_pair_for(pos.currency)])
            t = _touch(quotes.get(sym), s)
            ref = (t.bid if pos.side == "long" else t.ask) if t else pos.mark_price
            side = "buy" if pos.side == "long" else "sell"
            checks: list[Check] = []
            current_sl = [o for o in await broker.exit_orders(db, pos) if o.role == "stop_loss"]
            keep_trail = (trail is not None and bool(current_sl)
                          and current_sl[0].trail_kind == trail.kind
                          and current_sl[0].trail_value == trail.value)
            tr: broker.TrailSpec | None = None
            if trail is not None:
                if keep_trail:
                    stop_loss = current_sl[0].stop_price
                    tr = broker.TrailSpec(trail.kind, trail.value,
                                          current_sl[0].trail_ref or ref)  # type: ignore[arg-type]
                    checks.append(Check("trailing_stop", True,
                                        f"Trailing stop {trail.describe()} unchanged; stays "
                                        f"at {stop_loss}", trail.describe(), str(ref)))
                elif t is None:
                    checks.append(Check("trailing_stop", False, "A trailing stop needs a live "
                                        "quote to start from", trail.describe(), None))
                    stop_loss = None
                else:
                    stop_loss = trail_level(broker.exit_side(pos), ref, trail.kind, trail.value)
                    tr = broker.TrailSpec(trail.kind, trail.value, ref)
                    ok_px = stop_loss > 0
                    checks.append(Check("trailing_stop", ok_px,
                                        f"Trailing stop {trail.describe()} behind the best "
                                        f"price; starts at {stop_loss} and only tightens"
                                        if ok_px else
                                        "The trail distance is larger than the price",
                                        trail.describe(), str(ref)))
                    if not ok_px:
                        stop_loss = None
            if trail is not None and stop_loss is None:
                pass  # the trailing check above failed and says why
            elif stop_loss is None:
                checks.append(Check("stop_loss", not s.require_stop_loss,
                                    "A stop-loss is required by your risk settings"
                                    if s.require_stop_loss else "Stop-loss removed"))
            else:
                ok = stop_side_ok(side, ref, stop_loss)
                checks.append(Check("stop_loss", ok,
                                    "Stop-loss on the protective side of the current price"
                                    if ok else "That stop is through the current price and "
                                    "would fill at once; close the position instead",
                                    str(stop_loss), str(ref)))
                old_stop = current_sl[0].stop_price if current_sl else None
                fx = fx_to_usd(pos.currency, mids(quotes)) or pos.fx_entry
                new_risk = (pos.entry_price - stop_loss) * pos.qty * pos.multiplier * fx
                if pos.side == "short":
                    new_risk = -new_risk
                old_risk = None
                if old_stop is not None:
                    old_risk = (pos.entry_price - old_stop) * pos.qty * pos.multiplier * fx
                    old_risk = old_risk if pos.side == "long" else -old_risk
                val, _ = await self._valuation(db, acct, s, now)
                limit = val.equity * s.max_risk_per_trade_pct / 100
                widening = old_risk is None or new_risk > old_risk
                checks.append(Check("risk_per_trade", not widening or new_risk <= limit,
                                    "Moving a stop further away must keep the trade within "
                                    f"{pct(s.max_risk_per_trade_pct)} of equity",
                                    usd(max(new_risk, Decimal(0))), usd(limit)))
            if take_profit is not None:
                ok = target_side_ok(side, ref, take_profit)
                checks.append(Check("take_profit", ok,
                                    "Take-profit beyond the current price" if ok else
                                    "That target is already reached; close the position "
                                    "instead", str(take_profit), str(ref)))
            ok = accepted(checks)
            if ok:
                if not keep_trail:
                    await broker.set_exit(db, pos, "stop_loss", stop_loss, now, tr)
                await broker.set_exit(db, pos, "take_profit", take_profit, now)
            self._event(db, acct, "position.modified" if ok else "position.modify_rejected", ok,
                        f"Stop {stop_loss}, target {take_profit}" if ok else
                        f"Modification rejected: {first_failure(checks)}", symbol=sym,
                        checks=checks, detail={"position_id": str(pos.id),
                                               "stop_loss": str(stop_loss),
                                               "take_profit": str(take_profit),
                                               "trail": None if trail is None else {
                                                   "kind": trail.kind,
                                                   "value": str(trail.value),
                                                   "from": str(tr.ref) if tr else None}})
            await db.commit()
        if ok:
            await self._publish("modify")
        return Result(ok, "Updated" if ok else f"Rejected: {first_failure(checks)}", checks,
                      position=pos)

    async def cancel_order(self, order_id: uuid.UUID) -> Result:
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            order = await db.get(PaperOrder, order_id)
            if order is None or order.account_id != acct.id:
                raise NotFound("order not found")
            if order.status != "working":
                raise Conflict(f"order is {order.status}")
            s, _ = await self._settings(db, acct, now, apply_pending=False)
            if order.role == "stop_loss" and s.require_stop_loss:
                msg = ("A stop-loss is required by your risk settings: move it, or close the "
                       "position")
                self._event(db, acct, "order.cancel_rejected", False, msg,
                            symbol=order.instrument.symbol, order_id=order.id)
                await db.commit()
                return Result(False, msg, order=order)
            broker.cancel(order, "cancelled by owner", now)
            self._event(db, acct, "order.cancelled", True, "Order cancelled",
                        symbol=order.instrument.symbol, order_id=order.id)
            await db.commit()
        await self._publish("cancel")
        return Result(True, "Cancelled", order=order)

    async def size(self, symbol: str, side: Literal["buy", "sell"], stop: Decimal | None,
                   entry: Decimal | None, risk_pct: Decimal | None, *,
                   otype: OrderType = "market", limit: Decimal | None = None,
                   stop_price: Decimal | None = None,
                   trail: Trail | None = None) -> tuple[SizeResult, dict]:
        """Position-size suggestion. Uses at most the configured risk per trade. Without an
        explicit entry it sizes from where the order is expected to fill (as submit checks)."""
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db, lock=False)
            inst = await self._instrument(db, symbol)
            sp = self._spec(inst)
            s, _ = await self._settings(db, acct, now, apply_pending=False)
            val, quotes = await self._valuation(db, acct, s, now,
                                                extra=[(inst.symbol, sp.currency)])
        t = _touch(quotes.get(inst.symbol), s)
        if entry is None:
            entry = expected_entry(side, otype, t, cost_model(s), limit=limit, stop=stop_price)
            if entry is None:
                raise Conflict("no live quote to size from; enter an entry price"
                               if otype == "market" else
                               f"a {otype} order needs its trigger/limit price to size from")
        if trail is not None:  # sized from where the trailing stop starts, as submit checks
            stop = trail_level(opposite(side), entry, trail.kind, trail.value)
            if stop <= 0:
                raise Conflict("the trail distance is larger than the price")
        if stop is None:
            raise Conflict("a stop-loss or a trailing stop is needed to size from")
        if not stop_side_ok(side, entry, stop):
            raise Conflict(f"a {side} stop must be {'below' if side == 'buy' else 'above'} "
                           f"the entry {entry}")
        fx = fx_to_usd(sp.currency, mids(quotes))
        if fx is None:
            raise Conflict(f"no live quote to convert {sp.currency} to USD")
        used = min(risk_pct or s.max_risk_per_trade_pct, s.max_risk_per_trade_pct)
        r = size(equity=val.equity, risk_pct=used, entry=entry, stop=stop,
                 multiplier=sp.multiplier, fx=fx, step=sp.qty_step,
                 slippage_bps=s.slippage_bps, fee_bps=s.fee_bps)
        return r, {"entry": entry, "stop": stop, "risk_pct": used, "equity": val.equity, "fx": fx,
                   "multiplier": sp.multiplier, "qty_step": sp.qty_step}

    # ------------------------------------------------------------------ account / settings
    async def update_settings(self, new: RiskSettings) -> dict[str, Any]:
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            s, row = await self._settings(db, acct, now, apply_pending=True)
            never_traded = not await db.scalar(select(func.count()).select_from(PaperFill)
                                               .where(PaperFill.account_id == acct.id))
            if never_traded:
                now_s, later = new, {}
            else:
                now_s, later = split_change(s, new)
            _, end = session_bounds(now, s.session_reset, s.session_timezone)
            applied = sorted(k for k, v in now_s.model_dump().items() if s.model_dump()[k] != v)
            row.values = _settings_json(now_s)
            if later:
                full = _settings_json(RiskSettings(**{**now_s.model_dump(), **later}))
                row.pending = {k: full[k] for k in later}
                row.pending_from = end
            else:
                row.pending, row.pending_from = None, None
            msg = (f"Applied now: {', '.join(applied) or 'nothing'}"
                   + (f"; looser changes scheduled for the session reset "
                      f"({end.isoformat()}): {', '.join(sorted(later))}" if later else ""))
            self._event(db, acct, "settings.changed", True, msg, detail={
                "applied": applied, "scheduled": sorted(later),
                "effective_at": end.isoformat() if later else None,
                "fresh_account": never_traded})
            await db.commit()
        await self._publish("settings")
        return {"applied": applied, "scheduled": sorted(later),
                "effective_at": end if later else None, "message": msg}

    async def lock_self(self, note: str | None) -> Lockout:
        """A self-imposed lockout until the session resets. It cannot be lifted early."""
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            s, _ = await self._settings(db, acct, now, apply_pending=False)
            _, end = session_bounds(now, s.session_reset, s.session_timezone)
            existing = await self._active_lockout(db, acct, now)
            if existing is not None and existing.until >= end:
                return existing
            lo = Lockout(account_id=acct.id, reason="self", created_at=now, until=end,
                         message="You locked yourself out of new positions until the session "
                                 "resets" + (f": {note}" if note else "."))
            db.add(lo)
            n = await self._cancel_entries(db, acct, "self-imposed lockout", now)
            self._event(db, acct, "lockout.created", True, lo.message,
                        detail={"reason": "self", "until": end.isoformat(),
                                "cancelled_entry_orders": n})
            await db.commit()
        await self._publish("lockout")
        return lo

    async def reset(self, starting_balance: Decimal) -> PaperAccount:
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            if await self._active_lockout(db, acct, now) is not None:
                raise Conflict("A lockout is active; the account cannot be reset until the "
                               "session resets")
            open_n = await db.scalar(select(func.count()).select_from(PaperPosition).where(
                PaperPosition.account_id == acct.id, PaperPosition.status == "open"))
            if open_n:
                raise Conflict("Close all open positions before resetting the account")
            s, row = await self._settings(db, acct, now, apply_pending=True)
            n = await self._cancel_entries(db, acct, "account reset", now)
            acct.status, acct.archived_at = "archived", now
            self._event(db, acct, "account.archived", True,
                        f"Account archived by reset ({n} working orders cancelled)",
                        detail={"final_cash": str(acct.cash)})
            await db.flush()
            new = PaperAccount(name="Paper account", currency="USD",
                               starting_balance=starting_balance, cash=starting_balance,
                               status="active", created_at=now)
            db.add(new)
            await db.flush()
            db.add(RiskSettingsRow(account_id=new.id, values=row.values, pending=row.pending,
                                   pending_from=row.pending_from))
            db.add(EquitySnapshot(account_id=new.id, ts=now, equity=starting_balance,
                                  cash=starting_balance, unrealized=Decimal(0)))
            self._event(db, new, "account.created", True,
                        f"Paper account opened with {usd(starting_balance)} "
                        f"(reset of account #{acct.id})",
                        detail={"starting_balance": str(starting_balance),
                                "previous_account": acct.id})
            await db.commit()
        await self._publish("reset")
        return new

    async def overview(self) -> dict[str, Any]:
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db, lock=False)
            s, row = await self._settings(db, acct, now, apply_pending=False)
            val, quotes = await self._valuation(db, acct, s, now)
            start, end = session_bounds(now, s.session_reset, s.session_timezone)
            sess = await db.get(AccountSession, (acct.id, start))
            lockout = await self._active_lockout(db, acct, now)
            realized_today = await db.scalar(
                select(func.coalesce(func.sum(PaperFill.realized_pnl - PaperFill.fee), 0))
                .where(PaperFill.account_id == acct.id, PaperFill.ts >= start)) or Decimal(0)
            fees_today = await db.scalar(
                select(func.coalesce(func.sum(PaperFill.fee), 0))
                .where(PaperFill.account_id == acct.id, PaperFill.ts >= start,
                       PaperFill.realized_pnl.is_(None))) or Decimal(0)
            exits = {}
            for v in val.positions:
                exits[v.position.id] = await broker.exit_orders(db, v.position)
        start_eq = sess.start_equity if sess else val.equity
        return {"account": acct, "settings": s, "pending": row.pending,
                "pending_from": row.pending_from, "valuation": val, "quotes": quotes,
                "session": {"start": start, "end": end, "start_equity": start_eq,
                            "recorded": sess is not None,
                            "loss": max(start_eq - val.equity, Decimal(0)),
                            "loss_limit": q(start_eq * s.max_daily_loss_pct / 100),
                            "realized": q(Decimal(realized_today) - Decimal(fees_today))},
                "lockout": lockout, "exits": exits}

    # ------------------------------------------------------------------ worker entry points
    async def watch_list(self) -> WatchList:
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db, lock=False)
            s, _ = await self._settings(db, acct, now, apply_pending=False)
            orders = (await db.scalars(select(PaperOrder).where(
                PaperOrder.account_id == acct.id, PaperOrder.status == "working"))).all()
            pos_rows = (await db.execute(
                select(Instrument.symbol, Instrument.currency)
                .join(PaperPosition, PaperPosition.instrument_id == Instrument.id)
                .where(PaperPosition.account_id == acct.id,
                       PaperPosition.status == "open"))).all()
        pos_syms = {r.symbol for r in pos_rows}
        ccys = {r.currency for r in pos_rows} | {o.instrument.currency for o in orders}
        fx_syms = {sym for c in ccys - {"USD", "%"} for sym in fx_pair_for(c)}
        by_sym: dict[str, list[WatchOrder]] = {}
        for o in orders:
            by_sym.setdefault(o.instrument.symbol, []).append(WatchOrder(
                o.id, o.side, o.type, o.role, o.limit_price, o.stop_price,  # type: ignore[arg-type]
                o.armed, o.trail_ref if o.trail_kind else None))
        return WatchList(by_sym, pos_syms, fx_syms, cost_model(s), s)

    async def on_quote(self, symbol: str, qs: QuoteSnap) -> int:
        """Execute working orders for ``symbol`` that this live quote triggers, and refresh
        position marks. Returns the number of fills. Exits run before entries."""
        now = self.clock()
        fills = 0
        async with self.sm() as db:
            acct = await self._account(db)
            s, _ = await self._settings(db, acct, now, apply_pending=False)
            info = quote_info(qs, now)
            t = _touch(qs, s)
            if t is None or info is None or not quote_check(info, s).passed:
                return 0  # never execute on simulated, historical, disallowed or stale quotes
            inst = await self._instrument(db, symbol)
            sp = self._spec(inst)
            orders = list((await db.scalars(select(PaperOrder).where(
                PaperOrder.account_id == acct.id, PaperOrder.status == "working",
                PaperOrder.instrument_id == inst.id))).all())
            orders.sort(key=lambda o: 0 if o.role in ("stop_loss", "take_profit") else 1)
            quotes: dict[str, QuoteSnap] | None = None
            cost = cost_model(s)
            for o in orders:  # trailing stops follow this quote before anything fills on it
                moved = broker.ratchet(o, t, now)
                if moved is not None:
                    self._log_trail(db, acct, o, symbol, moved, qs, now)
            for o in orders:
                if o.status != "working":
                    continue  # cancelled by an OCO sibling on this same quote
                res = evaluate(o.side, o.type, t, cost,  # type: ignore[arg-type]
                               limit=o.limit_price, stop=o.stop_price, armed=o.armed)
                if isinstance(res, Arm):
                    o.armed, o.updated_at = True, now
                    continue
                if not isinstance(res, Fill):
                    continue
                if o.role == "entry":
                    lockout = await self._active_lockout(db, acct, now)
                    if lockout is not None:
                        broker.cancel(o, "lockout active when the order triggered", now)
                        self._event(db, acct, "order.cancelled", False,
                                    f"Entry order triggered during a lockout and was "
                                    f"cancelled: {lockout.message}", symbol=symbol,
                                    order_id=o.id)
                        continue
                    if quotes is None:
                        quotes = await self.quotes([symbol, *fx_pair_for(sp.currency)])
                        quotes[symbol] = qs
                    if await self._try_entry(db, acct, o, inst, sp, s, t, qs, quotes,
                                             now) is not None:
                        fills += 1
                    continue
                pos = await db.get(PaperPosition, o.position_id) if o.position_id else None
                if pos is None or pos.status != "open":
                    broker.cancel(o, "position no longer open", now)
                    continue
                if quotes is None:
                    quotes = await self.quotes([symbol, *fx_pair_for(sp.currency)])
                    quotes[symbol] = qs
                fx = fx_to_usd(pos.currency, mids(quotes)) or pos.fx_entry
                realized = await broker.reduce_position(db, acct, o, pos, res, o.qty, qs,
                                                        fx=fx, cost=cost, now=now)
                label = ("Trailing stop" if o.trail_kind else "Stop-loss"
                         ) if o.role == "stop_loss" else "Take-profit"
                self._trail_log.pop(o.id, None)
                self._event(db, acct, f"{o.role}.filled", True,
                            f"{label} filled: {o.qty} {symbol} at {res.price} "
                            f"({usd(realized)} before fees)", symbol=symbol, order_id=o.id,
                            detail={"position_id": str(pos.id), "price": str(res.price),
                                    "trigger": str(o.stop_price or o.limit_price),
                                    "realized": str(realized), "basis": res.basis,
                                    "quote_as_of": qs.as_of.isoformat(),
                                    "trail": None if not o.trail_kind else {
                                        "kind": o.trail_kind, "value": str(o.trail_value),
                                        "best_price": str(o.trail_ref)}})
                fills += 1
            positions = (await db.scalars(select(PaperPosition).where(
                PaperPosition.account_id == acct.id, PaperPosition.status == "open",
                PaperPosition.instrument_id == inst.id))).all()
            for p in positions:
                if now - p.mark_at >= MARK_EVERY:
                    p.mark_price = t.bid if p.side == "long" else t.ask
                    p.mark_at, p.mark_source = qs.as_of, qs.source
            if fills:
                val, _ = await self._valuation(db, acct, s, now)
                await self._snapshot(db, acct, val, now, force=True)
            await db.commit()
        if fills:
            await self._publish("fill")
        return fills

    def _log_trail(self, db: AsyncSession, acct: PaperAccount, o: PaperOrder, symbol: str,
                   moved: tuple[Decimal, Decimal], qs: QuoteSnap, now: datetime) -> None:
        """Record a trailing stop's moves, at most once per TRAIL_LOG_EVERY per order."""
        last = self._trail_log.get(o.id)
        if last is not None and now - last[0] < TRAIL_LOG_EVERY:
            self._trail_log[o.id] = (last[0], last[1], last[2] + 1)
            return
        frm, n = (last[1], last[2] + 1) if last else (moved[0], 1)
        self._trail_log[o.id] = (now, moved[1], 0)
        if len(self._trail_log) > 10_000:
            self._trail_log.clear()
        self._event(db, acct, "stop_loss.trailed", True,
                    f"Trailing stop moved {frm} → {moved[1]} ({n} move{'s' if n > 1 else ''}; "
                    f"best price {o.trail_ref})", symbol=symbol, order_id=o.id,
                    detail={"position_id": str(o.position_id), "from": str(frm),
                            "to": str(moved[1]), "moves": n, "best_price": str(o.trail_ref),
                            "trail": {"kind": o.trail_kind, "value": str(o.trail_value)},
                            "quote": {"bid": str(qs.bid), "ask": str(qs.ask),
                                      "source": qs.source, "as_of": qs.as_of.isoformat()}})

    async def check(self) -> dict[str, Any]:
        """Periodic: apply due settings, open the session baseline, enforce the daily-loss
        lockout and record the equity curve."""
        await self._ensure_account()
        now = self.clock()
        async with self.sm() as db:
            acct = await self._account(db)
            s, _ = await self._settings(db, acct, now, apply_pending=True)
            val, _ = await self._valuation(db, acct, s, now)
            _, end, start_eq = await self._session(db, acct, s, now, val.equity)
            before = await self._active_lockout(db, acct, now)
            lo = await self._enforce_daily_loss(db, acct, s, val, start_eq, end, now)
            await self._snapshot(db, acct, val, now)
            await db.commit()
        if lo is not None and before is None:
            await self._publish("lockout")
        return {"equity": val.equity, "locked": lo is not None}
