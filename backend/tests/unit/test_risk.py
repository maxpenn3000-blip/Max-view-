"""Pure risk, fill, sizing, session and statistics logic."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.execution.fills import Arm, CostModel, Fill, evaluate, expected_entry, touch
from app.journal.stats import ClosedTrade, compute, max_drawdown
from app.risk.rules import (
    AccountView,
    OrderIntent,
    QuoteInfo,
    RiskSettings,
    accepted,
    daily_loss_breached,
    pre_trade,
    split_change,
    trade_risk,
)
from app.risk.session import session_bounds
from app.risk.sizing import size
from app.risk.specs import floor_step, on_step, spec
from app.risk.valuation import fx_to_usd, pnl

COST = CostModel(slippage_bps=D(10), model_spread_bps=D(20), fee_bps=D(0))
T = touch(D("99"), D("101"), None, D(0))
assert T is not None


# ---------------------------------------------------------------- fills
def test_expected_entry_is_where_the_fill_lands() -> None:
    assert expected_entry("buy", "market", T, COST) == D("101.101")  # ask + 10 bps
    assert expected_entry("sell", "market", T, COST) == D("98.901")
    assert expected_entry("buy", "market", None, COST) is None
    assert expected_entry("buy", "limit", T, COST, limit=D("100")) == D("100")
    assert expected_entry("buy", "stop", T, COST, stop=D("105")) == D("105.105")
    # already through the stop: it fills at the touch plus slippage
    assert expected_entry("buy", "stop", T, COST, stop=D("100")) == D("101.101")
    assert expected_entry("sell", "stop_limit", T, COST, stop=D("95"), limit=D("94")) == D("94")


@given(st.decimals(min_value=1, max_value=100000, places=2),
       st.decimals(min_value=0, max_value=50, places=2), st.sampled_from(["buy", "sell"]))
def test_a_market_fill_never_lands_beyond_the_expected_entry(px: D, slip: D, side: str) -> None:
    t = touch(px, px + 1, None, D(0))
    assert t is not None
    c = CostModel(slippage_bps=slip)
    f = evaluate(side, "market", t, c)  # type: ignore[arg-type]
    assert isinstance(f, Fill) and f.price == expected_entry(side, "market", t, c)  # type: ignore[arg-type]


def test_touch_uses_bid_ask_or_labels_a_modelled_spread() -> None:
    assert T.basis == "quoted"
    m = touch(None, None, D("100"), D(20))
    assert m is not None and m.basis == "modelled"
    assert (m.bid, m.ask) == (D("99.9"), D("100.1"))
    assert touch(None, None, None, D(20)) is None


def test_market_fills_at_the_touch_with_adverse_slippage() -> None:
    buy = evaluate("buy", "market", T, COST)
    sell = evaluate("sell", "market", T, COST)
    assert isinstance(buy, Fill) and buy.price == D("101.101")
    assert isinstance(sell, Fill) and sell.price == D("98.901")


def test_limit_fills_only_when_reachable_and_never_worse_than_limit() -> None:
    assert evaluate("buy", "limit", T, COST, limit=D("100")) is None
    f = evaluate("buy", "limit", T, COST, limit=D("102"))
    assert isinstance(f, Fill) and f.price == D("101") and f.slippage_bps == 0
    assert evaluate("sell", "limit", T, COST, limit=D("100")) is None
    f = evaluate("sell", "limit", T, COST, limit=D("98"))
    assert isinstance(f, Fill) and f.price == D("99")


def test_stop_triggers_on_cross_and_gaps_fill_at_the_gapped_price() -> None:
    assert evaluate("sell", "stop", T, COST, stop=D("95")) is None
    gap = touch(D("90"), D("90.5"), None, D(0))
    assert gap is not None
    f = evaluate("sell", "stop", gap, COST, stop=D("95"))
    assert isinstance(f, Fill) and f.price < D("90")  # worse than the stop: a real gap


def test_stop_limit_arms_then_fills_only_inside_the_limit() -> None:
    hit = touch(D("104"), D("105"), None, D(0))
    assert hit is not None
    assert isinstance(evaluate("buy", "stop_limit", hit, COST, stop=D("103"),
                               limit=D("104.5")), Arm)
    f = evaluate("buy", "stop_limit", hit, COST, stop=D("103"), limit=D("106"))
    assert isinstance(f, Fill) and f.armed and f.price == D("105")
    back = touch(D("103.5"), D("104"), None, D(0))
    assert back is not None
    f2 = evaluate("buy", "stop_limit", back, COST, stop=D("103"), limit=D("104.5"), armed=True)
    assert isinstance(f2, Fill) and not f2.armed


prices = st.decimals(min_value=D("0.01"), max_value=D("100000"), places=2)


@given(bid=prices, spread=st.decimals(min_value=0, max_value=D("50"), places=2), lim=prices)
@settings(max_examples=200)
def test_limit_fill_never_worse_than_limit_property(bid: D, spread: D, lim: D) -> None:
    t = touch(bid, bid + spread, None, D(0))
    assert t is not None
    for side in ("buy", "sell"):
        f = evaluate(side, "limit", t, COST, limit=lim)  # type: ignore[arg-type]
        if isinstance(f, Fill):
            assert (f.price <= lim) if side == "buy" else (f.price >= lim)


# ---------------------------------------------------------------- specs / valuation
def test_specs_and_steps() -> None:
    assert spec("ES1!", "future", "USD").multiplier == 50
    assert not spec("US10Y", "index", "%").tradable
    assert on_step(D("0.5"), D("0.00000001")) and not on_step(D("1.5"), D(1))
    assert floor_step(D("12.9"), D(1)) == 12 and floor_step(D("-1"), D(1)) == 0


def test_fx_conversion_needs_a_real_quote() -> None:
    assert fx_to_usd("USD", {}) == 1
    assert fx_to_usd("JPY", {}) is None
    assert fx_to_usd("JPY", {"USD/JPY": D("150")}) == D("0.0066666667")
    assert fx_to_usd("GBP", {"GBP/USD": D("1.25")}) == D("1.25")
    assert pnl("short", D(2), D(100), D(90), D(1), D(1)) == D(20)


# ---------------------------------------------------------------- settings changes
def test_tightening_applies_now_loosening_waits_for_the_session_reset() -> None:
    old = RiskSettings()
    new = RiskSettings(max_risk_per_trade_pct=D("0.5"), max_daily_loss_pct=D(5),
                       require_stop_loss=True, session_reset="00:00")
    now, later = split_change(old, new)
    assert now.max_risk_per_trade_pct == D("0.5")
    assert now.max_daily_loss_pct == D(3)
    assert later == {"max_daily_loss_pct": D(5), "session_reset": "00:00"}
    _, later2 = split_change(old, RiskSettings(require_stop_loss=False))
    assert later2 == {"require_stop_loss": False}


def test_settings_validation() -> None:
    with pytest.raises(ValidationError):
        RiskSettings(max_risk_per_trade_pct=D(50))
    with pytest.raises(ValidationError):
        RiskSettings(session_timezone="Mars/Olympus")
    with pytest.raises(ValidationError):
        RiskSettings(max_exposure_pct={"bonds": D(10)})
    with pytest.raises(ValidationError):
        RiskSettings.model_validate({"unknown_field": 1})


# ---------------------------------------------------------------- pre-trade
S = RiskSettings()
LIVE = QuoteInfo("realtime", 1.0, 0, "coinbase")
ACCT = AccountView(equity=D(100_000), session_start_equity=D(100_000), open_count=0)


def intent(**kw: object) -> OrderIntent:
    base: dict[str, object] = dict(asset_class="crypto", side="buy", qty=D("0.1"),
                                   entry=D(60_000), stop_loss=D(59_000), take_profit=None,
                                   multiplier=D(1), qty_step=D("0.00000001"), fx=D(1))
    base.update(kw)
    return OrderIntent(**base)  # type: ignore[arg-type]


def failed(checks: list) -> set[str]:
    return {c.name for c in checks if not c.passed}


def test_a_well_formed_order_passes_every_check() -> None:
    checks = pre_trade(intent(), ACCT, S, LIVE)
    assert accepted(checks), failed(checks)


@pytest.mark.parametrize("kw,acct,qi,expect", [
    ({"stop_loss": None}, ACCT, LIVE, "stop_loss"),
    ({"stop_loss": D(61_000)}, ACCT, LIVE, "stop_loss"),
    ({"take_profit": D(50_000)}, ACCT, LIVE, "take_profit"),
    ({"qty": D(2)}, ACCT, LIVE, "risk_per_trade"),
    ({"qty": D(2), "stop_loss": D(59_990)}, ACCT, LIVE, "exposure"),
    ({"fx": None}, ACCT, LIVE, "fx_conversion"),
    ({"qty": D("1.5"), "qty_step": D(1)}, ACCT, LIVE, "quantity"),
    ({}, AccountView(D(100_000), D(100_000), 5), LIVE, "open_positions"),
    ({}, AccountView(D(96_000), D(100_000), 0), LIVE, "daily_loss"),
    ({}, AccountView(D(100_000), D(100_000), 0, lockout="daily loss"), LIVE, "not_locked_out"),
    ({}, ACCT, None, "live_quote"),
    ({}, ACCT, QuoteInfo("realtime", 120.0, 0, "coinbase"), "live_quote"),
    ({}, ACCT, QuoteInfo("delayed", 1.0, 900, "x"), "live_quote"),
    ({}, ACCT, QuoteInfo("simulated", 0.0, 0, "x"), "live_quote"),
    ({"tradable": False, "untradable_reason": "yield"}, ACCT, LIVE, "tradable"),
])
def test_each_rule_rejects_what_it_should(kw: dict, acct: AccountView, qi: QuoteInfo | None,
                                          expect: str) -> None:
    checks = pre_trade(intent(**kw), acct, S, qi)
    assert expect in failed(checks)
    assert not accepted(checks)


def test_short_stop_must_be_above_entry() -> None:
    ok = pre_trade(intent(side="sell", stop_loss=D(61_000), take_profit=D(55_000)), ACCT, S,
                   LIVE)
    assert accepted(ok), failed(ok)


def test_daily_loss_breach_threshold() -> None:
    assert not daily_loss_breached(D(100_000), D(97_001), S)
    assert daily_loss_breached(D(100_000), D(97_000), S)


# ---------------------------------------------------------------- sizing
def test_size_respects_budget_and_step() -> None:
    r = size(equity=D(100_000), risk_pct=D(1), entry=D(60_000), stop=D(59_000),
             multiplier=D(1), fx=D(1), step=D("0.00000001"))
    assert r.qty == D(1) and r.risk_at_qty == D(1000)
    fx = size(equity=D(10_000), risk_pct=D(1), entry=D("1.1000"), stop=D("1.0950"),
              multiplier=D(1), fx=D(1), step=D(1))
    assert fx.qty == D(20_000)
    with pytest.raises(ValueError):
        size(equity=D(1), risk_pct=D(1), entry=D(1), stop=D(1), multiplier=D(1), fx=D(1),
             step=D(1))


@given(equity=st.decimals(min_value=D(100), max_value=D(10_000_000), places=2),
       risk=st.decimals(min_value=D("0.01"), max_value=D(10), places=2),
       entry=st.decimals(min_value=D("0.5"), max_value=D(100_000), places=4),
       dist=st.decimals(min_value=D("0.0001"), max_value=D("0.3"), places=4),
       side=st.sampled_from(["buy", "sell"]),
       step=st.sampled_from([D("0.00000001"), D(1)]))
@settings(max_examples=300, deadline=None)
def test_sized_orders_always_pass_the_risk_check(equity: D, risk: D, entry: D, dist: D,
                                                  side: str, step: D) -> None:
    stop = entry * (1 - dist) if side == "buy" else entry * (1 + dist)
    s = RiskSettings(max_risk_per_trade_pct=risk, slippage_bps=D(5), fee_bps=D(3))
    r = size(equity=equity, risk_pct=risk, entry=entry, stop=stop, multiplier=D(1), fx=D(1),
             step=step, slippage_bps=s.slippage_bps, fee_bps=s.fee_bps)
    if r.qty == 0:
        return
    i = intent(side=side, qty=r.qty, entry=entry, stop_loss=stop, qty_step=step)
    measured, _ = trade_risk(i, s)
    assert measured <= equity * risk / 100 + D("0.000001")


# ---------------------------------------------------------------- sessions
def test_session_bounds_new_york_17h_across_dst() -> None:
    summer = datetime(2026, 7, 1, 20, 0, tzinfo=UTC)  # 16:00 EDT
    start, end = session_bounds(summer, "17:00", "America/New_York")
    assert start == datetime(2026, 6, 30, 21, 0, tzinfo=UTC)
    assert end == datetime(2026, 7, 1, 21, 0, tzinfo=UTC)
    winter = datetime(2026, 12, 19, 23, 0, tzinfo=UTC)  # 18:00 EST
    start, end = session_bounds(winter, "17:00", "America/New_York")
    assert start == datetime(2026, 12, 19, 22, 0, tzinfo=UTC)
    assert end - start == timedelta(days=1)


@given(st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2035, 1, 1),
                    timezones=st.just(UTC)),
       st.sampled_from(["America/New_York", "Europe/London", "UTC", "Asia/Tokyo"]),
       st.sampled_from(["00:00", "17:00", "02:30", "23:59"]))
@settings(max_examples=200, deadline=None)
def test_session_always_contains_now(now: datetime, tz: str, reset: str) -> None:
    start, end = session_bounds(now, reset, tz)
    assert start <= now < end
    assert timedelta(hours=22) <= end - start <= timedelta(hours=26)


# ---------------------------------------------------------------- stats
def test_stats_and_drawdown() -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    trades = [ClosedTrade(D(200), D(2), t0), ClosedTrade(D(-100), D(-1), t0 + timedelta(1)),
              ClosedTrade(D(-50), None, t0 + timedelta(2)), ClosedTrade(D(0), D(0),
                                                                        t0 + timedelta(3))]
    s = compute(trades, [D(1000), D(1200), D(1100), D(1050), D(1300)])
    assert (s.trades, s.wins, s.losses, s.breakeven) == (4, 1, 2, 1)
    assert s.win_rate == D(25) and s.net_pnl == D(50) and s.expectancy == D("12.5")
    assert s.profit_factor == D("1.3333333333") and s.avg_r == D("0.3333333333")
    assert s.max_drawdown == D(150) and s.longest_losing_streak == 2
    empty = compute([], [])
    assert empty.win_rate is None and empty.profit_factor is None and empty.expectancy is None
    assert max_drawdown([D(5)]) == (D(0), None)


# ---------------------------------------------------------------- trailing stops
def test_trailing_stop_follows_new_highs_and_never_loosens() -> None:
    from app.execution.fills import Touch, trail, trail_level

    q = lambda b, a: Touch(D(b), D(a), "quoted")  # noqa: E731
    assert trail_level("sell", D(100), "amount", D(5)) == D(95)
    assert trail_level("buy", D(100), "percent", D(2)) == D(102)
    # long (sell stop): ref 100, stop 95, trail 5
    assert trail("sell", q(99, 100), "amount", D(5), D(100), D(95)) is None  # no new high
    assert trail("sell", q(104, 105), "amount", D(5), D(100), D(95)) == (D(104), D(99))
    # price falls back: nothing moves (the stop stays at 99)
    assert trail("sell", q(101, 102), "amount", D(5), D(104), D(99)) is None
    # new best bid, but a tighter stop already exists: ref moves, stop is kept
    assert trail("sell", q(104.5, 105), "amount", D(5), D(104), D(100)) == (D(104.5), D(100))
    # short (buy stop) follows the lowest ask
    assert trail("buy", q(89, 90), "percent", D(10), D(100), D(110)) == (D(90), D(99))


def test_trailing_distance_must_be_positive() -> None:
    from app.execution.fills import trail_level

    with pytest.raises(ValueError):
        trail_level("sell", D(100), "amount", D(0))


@settings(max_examples=300, deadline=None)
@given(side=st.sampled_from(["sell", "buy"]), kind=st.sampled_from(["amount", "percent"]),
       dist=st.decimals(min_value=D("0.01"), max_value=D(20), places=2),
       moves=st.lists(st.decimals(min_value=D(-5), max_value=D(5), places=2), max_size=60))
def test_trailing_stop_properties(side: str, kind: str, dist: D, moves: list[D]) -> None:
    """Over any real price path: the stop only tightens, and every move leaves it on the
    protective side of the price that caused it (so the move itself never fills it)."""
    from app.execution.fills import Touch, trail, trail_level

    px = D(100)
    ref = px
    stop = trail_level(side, ref, kind, dist)  # type: ignore[arg-type]
    for m in moves:
        px = max(D(1), px + m)
        t = Touch(px, px + D("0.1"), "quoted")
        res = trail(side, t, kind, dist, ref, stop)  # type: ignore[arg-type]
        if res is None:
            continue
        new_ref, new_stop = res
        assert (new_stop >= stop) if side == "sell" else (new_stop <= stop)
        assert (new_stop < t.bid) if side == "sell" else (new_stop > t.ask)
        assert (new_ref > ref) if side == "sell" else (new_ref < ref)
        ref, stop = new_ref, new_stop
