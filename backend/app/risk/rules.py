"""Risk rules (pure). Every order decision is a list of named checks with the value measured
and the limit applied, so a rejection always says exactly why and an acceptance is auditable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.execution.fills import BPS, q
from app.risk.specs import on_step

ASSET_CLASSES = ("forex", "stock", "etf", "future", "commodity", "index", "crypto")

DEFAULT_EXPOSURE = {"forex": Decimal(500), "stock": Decimal(100), "etf": Decimal(100),
                    "future": Decimal(300), "commodity": Decimal(100), "index": Decimal(100),
                    "crypto": Decimal(100)}


class RiskSettings(BaseModel):
    """Account risk policy. Enforced by the backend on every order; the UI only displays it."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    max_risk_per_trade_pct: Decimal = Field(Decimal("1.0"), ge=Decimal("0.01"), le=10)
    max_daily_loss_pct: Decimal = Field(Decimal("3.0"), ge=Decimal("0.1"), le=50)
    max_open_positions: int = Field(5, ge=1, le=50)
    require_stop_loss: bool = True
    max_exposure_pct: dict[str, Decimal] = Field(default_factory=lambda: dict(DEFAULT_EXPOSURE))
    allow_delayed_quotes: bool = False
    max_quote_age_seconds: int = Field(30, ge=2, le=600)
    slippage_bps: Decimal = Field(Decimal(2), ge=0, le=100)
    model_spread_bps: Decimal = Field(Decimal(10), ge=0, le=500)
    fee_bps: Decimal = Field(Decimal(0), ge=0, le=100)
    session_reset: str = Field("17:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    session_timezone: str = "America/New_York"

    @field_validator("max_exposure_pct")
    @classmethod
    def _exposure(cls, v: dict[str, Decimal]) -> dict[str, Decimal]:
        unknown = set(v) - set(ASSET_CLASSES)
        if unknown:
            raise ValueError(f"unknown asset classes: {sorted(unknown)}")
        for k, pct in v.items():
            if not (Decimal(0) <= pct <= Decimal(2000)):
                raise ValueError(f"{k}: exposure cap must be 0..2000%")
        return {**DEFAULT_EXPOSURE, **v}

    @field_validator("session_timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {v!r}") from exc
        return v


# For each setting: which way is *stricter*. Stricter (or equal) changes apply immediately;
# anything looser - and session-boundary changes, which could reset the daily-loss count -
# waits until the next session reset.
_LOWER_IS_STRICTER = {"max_risk_per_trade_pct", "max_daily_loss_pct", "max_open_positions",
                      "max_quote_age_seconds"}
_HIGHER_IS_STRICTER = {"slippage_bps", "model_spread_bps", "fee_bps"}


def change_is_stricter(name: str, old: Any, new: Any) -> bool:
    if old == new:
        return True
    if name in _LOWER_IS_STRICTER:
        return new < old
    if name in _HIGHER_IS_STRICTER:
        return new > old
    if name == "require_stop_loss":
        return bool(new) and not old
    if name == "allow_delayed_quotes":
        return (not new) and bool(old)
    if name == "max_exposure_pct":
        return all(new[k] <= old.get(k, new[k]) for k in new)
    return False  # session_reset, session_timezone and anything new: scheduled


def split_change(old: RiskSettings, new: RiskSettings) -> tuple[RiskSettings, dict[str, Any]]:
    """(settings to apply now, looser changes to apply at the next session reset)."""
    now: dict[str, Any] = old.model_dump()
    later: dict[str, Any] = {}
    for name, value in new.model_dump().items():
        if change_is_stricter(name, now[name], value):
            now[name] = value
        else:
            later[name] = value
    return RiskSettings(**now), later


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    message: str
    value: str | None = None
    limit: str | None = None


@dataclass(frozen=True)
class QuoteInfo:
    feed_class: str
    age_seconds: float
    delay_seconds: int
    source: str


@dataclass(frozen=True)
class OrderIntent:
    asset_class: str
    side: Literal["buy", "sell"]
    qty: Decimal
    entry: Decimal  # expected entry price: limit/stop price, or the current touch for market
    stop_loss: Decimal | None
    take_profit: Decimal | None
    multiplier: Decimal
    qty_step: Decimal
    fx: Decimal | None  # instrument currency -> USD; None = cannot be converted from real data
    tradable: bool = True
    untradable_reason: str | None = None


@dataclass(frozen=True)
class AccountView:
    equity: Decimal
    session_start_equity: Decimal
    open_count: int  # open positions + working entry orders
    exposure: dict[str, Decimal] = field(default_factory=dict)  # USD notional by asset class
    lockout: str | None = None  # reason of an active lockout
    valuation_note: str | None = None


def pct(x: Decimal) -> str:
    return f"{q(x).quantize(Decimal('0.01'))}%"


def usd(x: Decimal) -> str:
    return f"${q(x).quantize(Decimal('0.01'))}"


def quote_check(qi: QuoteInfo | None, s: RiskSettings) -> Check:
    if qi is None:
        return Check("live_quote", False,
                     "No live quote for this instrument. Open its chart to start the stream, "
                     "or add the data source's keys.")
    if qi.feed_class not in ("realtime", "delayed"):
        return Check("live_quote", False,
                     f"Quote is {qi.feed_class}; paper orders fill only on live quotes.")
    if qi.feed_class == "delayed" and not s.allow_delayed_quotes:
        return Check("live_quote", False,
                     f"Quote from {qi.source} is delayed {qi.delay_seconds}s and delayed fills "
                     "are off in your risk settings.")
    max_age = s.max_quote_age_seconds + qi.delay_seconds
    if qi.age_seconds > max_age:
        return Check("live_quote", False,
                     f"Last quote from {qi.source} is {qi.age_seconds:.0f}s old (market closed "
                     "or stream down).", f"{qi.age_seconds:.0f}s", f"{max_age}s")
    return Check("live_quote", True, f"{qi.feed_class} quote from {qi.source}",
                 f"{qi.age_seconds:.0f}s", f"{max_age}s")


def stop_side_ok(side: str, entry: Decimal, stop: Decimal) -> bool:
    return stop < entry if side == "buy" else stop > entry


def target_side_ok(side: str, entry: Decimal, target: Decimal) -> bool:
    return target > entry if side == "buy" else target < entry


def trade_risk(i: OrderIntent, s: RiskSettings) -> tuple[Decimal, str]:
    """Worst-case loss in USD if the stop is hit (or the whole value with no stop), plus the
    modelled exit slippage and round-trip fees."""
    fx = i.fx or Decimal(0)
    value = i.qty * i.entry * i.multiplier * fx
    fees = value * s.fee_bps / BPS * 2
    if i.stop_loss is None:
        return q(value + fees), "no stop-loss: the whole position value counts as risk"
    per_unit = abs(i.entry - i.stop_loss) + i.stop_loss * s.slippage_bps / BPS
    return q(per_unit * i.qty * i.multiplier * fx + fees), "distance to stop + slippage + fees"


def pre_trade(i: OrderIntent, a: AccountView, s: RiskSettings,
              qi: QuoteInfo | None) -> list[Check]:
    """All checks for a new position-opening order. Every check is evaluated (no early exit)
    so the audit record is complete."""
    checks: list[Check] = []
    checks.append(Check("not_locked_out", a.lockout is None,
                        f"Locked out: {a.lockout}" if a.lockout else "No active lockout"))
    checks.append(Check("tradable", i.tradable,
                        i.untradable_reason or "Instrument can be paper-traded"))
    checks.append(quote_check(qi, s))
    checks.append(Check("quantity", on_step(i.qty, i.qty_step),
                        f"Quantity must be a positive multiple of {i.qty_step}",
                        str(i.qty), str(i.qty_step)))
    checks.append(Check("fx_conversion", i.fx is not None,
                        "Converted to USD from a live quote" if i.fx is not None else
                        "No live quote to convert this currency to USD; open the conversion "
                        "pair's chart (e.g. USD/JPY) first."))
    checks.append(Check("equity_positive", a.equity > 0, "Account equity must be positive",
                        usd(a.equity)))

    if i.stop_loss is None:
        checks.append(Check("stop_loss", not s.require_stop_loss,
                            "A stop-loss is required by your risk settings"
                            if s.require_stop_loss else "No stop-loss (allowed by settings)"))
    else:
        ok = stop_side_ok(i.side, i.entry, i.stop_loss)
        checks.append(Check("stop_loss", ok,
                            "Stop-loss on the protective side of the entry" if ok else
                            f"A {i.side} order's stop-loss must be "
                            f"{'below' if i.side == 'buy' else 'above'} the entry",
                            str(i.stop_loss), str(i.entry)))
    if i.take_profit is not None:
        ok = target_side_ok(i.side, i.entry, i.take_profit)
        checks.append(Check("take_profit", ok,
                            "Take-profit beyond the entry" if ok else
                            f"A {i.side} order's take-profit must be "
                            f"{'above' if i.side == 'buy' else 'below'} the entry",
                            str(i.take_profit), str(i.entry)))

    if i.fx is not None and a.equity > 0:
        risk, how = trade_risk(i, s)
        limit = a.equity * s.max_risk_per_trade_pct / 100
        checks.append(Check("risk_per_trade", risk <= limit,
                            f"Risk {usd(risk)} ({how}) vs {pct(s.max_risk_per_trade_pct)} of "
                            f"equity", usd(risk), usd(limit)))
        cls = i.asset_class
        cap_pct = s.max_exposure_pct.get(cls, Decimal(100))
        new_exp = a.exposure.get(cls, Decimal(0)) + i.qty * i.entry * i.multiplier * i.fx
        cap = a.equity * cap_pct / 100
        checks.append(Check("exposure", new_exp <= cap,
                            f"{cls} exposure after this order vs {pct(cap_pct)} of equity",
                            usd(new_exp), usd(cap)))

    loss = a.session_start_equity - a.equity
    loss_limit = a.session_start_equity * s.max_daily_loss_pct / 100
    checks.append(Check("daily_loss", loss < loss_limit,
                        f"Session loss vs {pct(s.max_daily_loss_pct)} of session-start equity"
                        + (f" ({a.valuation_note})" if a.valuation_note else ""),
                        usd(max(loss, Decimal(0))), usd(loss_limit)))
    checks.append(Check("open_positions", a.open_count + 1 <= s.max_open_positions,
                        "Open positions + working entry orders, including this one",
                        str(a.open_count + 1), str(s.max_open_positions)))
    return checks


def daily_loss_breached(start_equity: Decimal, equity: Decimal, s: RiskSettings) -> bool:
    return start_equity - equity >= start_equity * s.max_daily_loss_pct / 100


def accepted(checks: list[Check]) -> bool:
    return all(c.passed for c in checks)


def checks_json(checks: list[Check]) -> list[dict[str, Any]]:
    return [asdict(c) for c in checks]


def first_failure(checks: list[Check]) -> str | None:
    for c in checks:
        if not c.passed:
            return c.message
    return None
