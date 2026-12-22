"""TA engine tests: hand-built bar sequences with known answers, published reference
values, and properties (no look-ahead, determinism). Bars here are test fixtures."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain import Candle, Timeframe
from app.ta import indicators as ind
from app.ta.engine import MODULES, analyze, parse_indicator
from app.ta.model import DISCLAIMER, Direction, Kind, Status
from app.ta.orb import session_opens
from app.ta.series import Bars
from app.ta.structure import find_swings

T0 = datetime(2026, 12, 1, tzinfo=UTC)
TF = Timeframe.M15


def bars(rows, tf=TF, start=T0, complete=True):
    """rows: (open, high, low, close[, volume]) tuples."""
    out = []
    for i, r in enumerate(rows):
        o, h, lo, c = (D(str(x)) for x in r[:4])
        v = D(str(r[4])) if len(r) > 4 else D(1)
        out.append(Candle(ts=start + i * tf.duration, open=o, high=h, low=lo, close=c, volume=v,
                          complete=complete))
    return out


def run(cs, mods, **params):
    return analyze(cs, symbol="TEST", timeframe=TF, asset_class="crypto", modules=mods,
                   params={"warmup_bars": 0, **params})


def flat(n, p=100):
    return [(p, p + 1, p - 1, p)] * n


# ------------------------------------------------------------------ indicators
def test_sma_ema_match_naive_definitions():
    xs = [float(x) for x in range(1, 31)]
    s = ind.sma(xs, 5)
    assert s[:4] == [None] * 4 and s[4] == 3.0 and s[-1] == 28.0
    e = ind.ema(xs, 5)
    assert e[4] == 3.0  # seeded with SMA
    expect = 3.0
    for i in range(5, 30):
        expect = (2 / 6) * xs[i] + (1 - 2 / 6) * expect
        assert e[i] == pytest.approx(expect)


def test_rsi_matches_published_worked_example():
    # StockCharts "RSI" ChartSchool worked example (Wilder smoothing, 14 periods).
    closes = [44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245, 45.8433,
              46.0826, 45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028, 46.0328, 46.4116,
              46.2222, 45.6439]
    r = ind.rsi(closes, 14)
    assert r[13] is None
    assert r[14] == pytest.approx(70.53, abs=0.02)
    assert r[15] == pytest.approx(66.32, abs=0.02)
    assert r[16] == pytest.approx(66.55, abs=0.02)
    assert r[17] == pytest.approx(69.41, abs=0.02)
    assert r[18] == pytest.approx(66.36, abs=0.02)
    assert r[19] == pytest.approx(57.97, abs=0.02)


def test_rsi_extremes_and_flat():
    assert ind.rsi([float(i) for i in range(30)], 14)[-1] == 100.0
    assert ind.rsi([5.0] * 30, 14)[-1] == 50.0


def test_macd_is_ema_difference_and_signal():
    xs = [100 + 5 * (i % 7) - i * 0.3 for i in range(80)]
    line, sig, hist = ind.macd(xs)
    ef, es = ind.ema(xs, 12), ind.ema(xs, 26)
    assert line[25] == pytest.approx(ef[25] - es[25])
    assert line[24] is None and sig[32] is None and sig[33] is not None
    assert hist[50] == pytest.approx(line[50] - sig[50])
    with pytest.raises(ValueError):
        ind.macd(xs, 26, 12)


def test_atr_constant_range_and_gaps():
    n = 30
    assert ind.atr([11.0] * n, [9.0] * n, [10.0] * n, 14)[-1] == pytest.approx(2.0)
    # A gap up makes the true range include the previous close.
    tr = ind.true_range([10, 20], [9, 19], [9.5, 19.5])
    assert tr == [1, 10.5]


def test_relative_volume_uses_previous_bars_only():
    v = [10.0] * 20 + [30.0]
    assert ind.relative_volume(v, 20)[-1] == pytest.approx(3.0)


def test_indicator_parsing():
    assert parse_indicator("ema:50").key == "ema:50"
    assert parse_indicator("rsi").period == 14
    assert parse_indicator("macd").key == "macd"
    for bad in ("foo", "sma:0", "sma:9999"):
        with pytest.raises(ValueError):
            parse_indicator(bad)


# ------------------------------------------------------------------ swings & structure
def test_swing_is_known_only_after_right_bars():
    rows = flat(3) + [(100, 105, 99, 104)] + flat(3)
    b = Bars.from_candles(bars(rows), TF)
    sw = [s for s in find_swings(b, 3, 3) if s.high]
    assert len(sw) == 1 and sw[0].idx == 3 and sw[0].confirm_idx == 6
    det = next(d for d in run(bars(rows), ["swings"]).detections if d.kind is Kind.SWING_HIGH)
    assert det.detected_at == T0 + 7 * TF.duration  # close of bar 6, not bar 3
    assert det.disclaimer == DISCLAIMER


def _up_break_rows():
    # swing high 110 at bar 3, swing low 95 at bar 7, then a close at 112 (bar 11).
    return (flat(3) + [(100, 110, 99, 105)] + [(104, 106, 100, 101)] * 2 +
            [(100, 101, 97, 98)] + [(98, 99, 95, 96)] + [(97, 100, 96, 99)] * 3 +
            [(99, 113, 98, 112)] + [(112, 114, 111, 113)] * 3)


def test_bullish_break_of_structure_with_levels_and_invalidation():
    a = run(bars(_up_break_rows()), ["structure"])
    bos = [d for d in a.detections if d.kind in (Kind.BOS, Kind.CHOCH)]
    assert len(bos) == 1
    d = bos[0]
    assert d.kind is Kind.BOS and d.direction is Direction.BULLISH
    assert d.levels["broken_level"] == D(110) and d.levels["protective_swing"] == D(95)
    assert d.detected_at == T0 + 12 * TF.duration and d.status is Status.CONFIRMED
    assert d.invalidation_level == D(95) and "95" in d.invalidation
    assert "closed at 112" in d.explanation


def test_change_of_character_after_bearish_structure_and_later_invalidation():
    down = (flat(3) + [(100, 101, 90, 91)] + [(92, 96, 91, 95)] * 3 +
            [(95, 97, 85, 86)] + [(86, 88, 84, 87)] * 3)  # bearish BOS below 90 ... sets trend
    up = [(87, 99, 86, 98)]  # close above the latest swing high (96/97) → CHoCH
    later = [(98, 99, 80, 81)] * 4  # close below protective low → invalidated
    a = run(bars(down + up + later), ["structure"])
    kinds = [(d.kind, d.direction) for d in a.detections]
    assert (Kind.BOS, Direction.BEARISH) in kinds
    choch = next(d for d in a.detections if d.kind is Kind.CHOCH)
    assert choch.direction is Direction.BULLISH
    assert choch.status is Status.INVALIDATED
    assert choch.history[-1].price == D(81)


def test_order_block_is_last_opposite_candle_before_the_break():
    a = run(bars(_up_break_rows()), ["order_blocks"])
    ob = next(d for d in a.detections if d.kind is Kind.ORDER_BLOCK)
    assert ob.direction is Direction.BULLISH
    # Last down-close candle before the bar-11 break, searched back to the protective swing
    # low (bar 7). Bars 8-10 close up, so it is bar 7 itself.
    assert ob.formed_at == T0 + 7 * TF.duration
    assert ob.levels == {"top": D(99), "bottom": D(95)}
    assert ob.detected_at == T0 + 12 * TF.duration  # known only when the break closes


def test_liquidity_sweep_wick_beyond_close_inside():
    rows = flat(3) + [(100, 110, 99, 105)] + flat(4) + [(100, 112, 99, 104)] + flat(3)
    a = run(bars(rows), ["liquidity_sweeps", "structure"])
    sw = [d for d in a.detections if d.kind is Kind.LIQUIDITY_SWEEP]
    assert len(sw) == 1
    assert sw[0].direction is Direction.BEARISH
    assert sw[0].levels["swept_level"] == D(110) and sw[0].levels["sweep_extreme"] == D(112)
    assert not [d for d in a.detections if d.kind is Kind.BOS]  # no close beyond = no BOS


# ------------------------------------------------------------------ gaps & liquidity pools
def _atr_base(n=20):
    return [(100, 101, 99, 100)] * n  # ATR = 2


def test_bullish_fvg_then_mitigation_then_invalidation():
    rows = _atr_base() + [(100, 101, 99, 100.5), (101, 106, 101, 105.5), (105, 107, 104, 106),
                          (106, 106.5, 103, 104), (104, 104, 99, 99.5)]
    a = run(bars(rows), ["fvg"])
    f = next(d for d in a.detections if d.kind is Kind.FVG and d.direction is Direction.BULLISH)
    assert f.levels["bottom"] == D(101) and f.levels["top"] == D(104)
    assert [e.status for e in f.history] == [Status.MITIGATED, Status.INVALIDATED]
    assert f.history[0].price == D(103)
    assert "1.5" in f.explanation or "ATR" in f.explanation


def test_fvg_below_minimum_size_is_ignored():
    rows = _atr_base() + [(100, 101, 99, 100.5), (101, 102, 101, 101.8), (101.9, 102, 101.1, 102)]
    a = run(bars(rows), ["fvg"], fvg_min_atr=0.1)  # gap 0.1 < 0.2
    assert not [d for d in a.detections if d.kind is Kind.FVG]


def test_equal_highs_detected_and_taken():
    rows = (_atr_base(10) + [(100, 105, 99, 104)] + _atr_base(4) + [(100, 105.1, 99, 104)]
            + _atr_base(4) + [(104, 107, 103, 106)])
    a = run(bars(rows), ["equal_levels"])
    eq = next(d for d in a.detections if d.kind is Kind.EQUAL_HIGHS)
    assert eq.levels["pool"] == D("105.1")
    assert eq.status is Status.MITIGATED and eq.history[0].price == D(107)


def test_support_resistance_needs_min_touches():
    rows = []
    for _ in range(4):  # four swing lows near 90, highs vary
        rows += [(100, 101, 99, 100)] * 3 + [(95, 96, 90, 92)] + [(100, 101, 99, 100)] * 3
    a = run(bars(rows), ["support_resistance"], sr_min_touches=3)
    sr = [d for d in a.detections if d.kind is Kind.SUPPORT_RESISTANCE]
    assert sr and sr[0].levels["level"] == D(90) and sr[0].levels["touches"] == D(4)
    assert "support" in sr[0].explanation


def test_fibonacci_levels_of_latest_leg():
    rows = (_atr_base(10) + [(100, 101, 80, 81)] + [(85, 90, 84, 88)] * 3
            + [(90, 121, 89, 120)] + [(115, 116, 110, 112)] * 4)
    a = run(bars(rows), ["fibonacci"], fib_min_atr=3)
    fib = next(d for d in a.detections if d.kind is Kind.FIBONACCI)
    assert fib.direction is Direction.BULLISH
    assert fib.levels["0"] == D(121) and fib.levels["1"] == D(80)
    assert fib.levels["0.5"] == D("100.5")
    assert fib.levels["0.618"] == D(121) - D("0.618") * D(41)


def test_volume_spike_and_missing_volume_is_reported_not_invented():
    rows = [(100, 101, 99, 100, 10)] * 20 + [(100, 103, 99, 102, 40)]
    a = run(bars(rows), ["volume"])
    v = next(d for d in a.detections if d.kind is Kind.VOLUME_SPIKE)
    assert v.levels["relative_volume"] == D("4.00") and v.direction is Direction.BULLISH
    cs = [c.model_copy(update={"volume": None}) for c in bars(rows)]
    a2 = run(cs, ["volume"])
    assert not a2.detections and any("no volume" in n for n in a2.notes)


# ------------------------------------------------------------------ opening range
def test_session_opens_follow_daylight_saving():
    jan = session_opens(datetime(2026, 1, 6, tzinfo=UTC), datetime(2026, 1, 6, 23, tzinfo=UTC),
                        "stock")
    jul = session_opens(datetime(2026, 7, 7, tzinfo=UTC), datetime(2026, 7, 7, 23, tzinfo=UTC),
                        "stock")
    assert datetime(2026, 1, 6, 14, 30, tzinfo=UTC) in jan  # EST
    assert datetime(2026, 7, 7, 13, 30, tzinfo=UTC) in jul  # EDT


def test_crypto_opening_range_breakout_and_failed_breakout():
    start = datetime(2026, 12, 2, tzinfo=UTC)  # 00:00 UTC session open
    rows = [(100, 102, 98, 101), (101, 103, 99, 100)]  # range 98..103 (30 min on 15m)
    rows += [(100, 102, 99, 101)] * 3 + [(101, 105, 100, 104)]  # breakout close 104
    rows += [(104, 104, 101, 102)]  # back inside: invalidated
    a = analyze(bars(rows, start=start), symbol="X", timeframe=TF, asset_class="crypto",
                modules=["orb"], params={"warmup_bars": 0})
    orb = a.detections[0]
    assert orb.kind is Kind.OPENING_RANGE_BREAKOUT and orb.direction is Direction.BULLISH
    assert orb.levels["range_high"] == D(103) and orb.levels["range_low"] == D(98)
    assert orb.detected_at == start + 6 * TF.duration
    assert orb.status is Status.INVALIDATED


def test_opening_range_with_missing_bar_is_skipped():
    start = datetime(2026, 12, 2, tzinfo=UTC)
    cs = bars([(100, 102, 98, 101), (101, 103, 99, 100)] + [(101, 110, 100, 109)] * 3,
              start=start)
    del cs[1]  # one opening-range bar missing
    a = analyze(cs, symbol="X", timeframe=TF, asset_class="crypto", modules=["orb"],
                params={"warmup_bars": 0})
    assert a.detections == []


def test_orb_needs_small_timeframe():
    a = analyze(bars(flat(10), tf=Timeframe.H4), symbol="X", timeframe=Timeframe.H4,
                asset_class="crypto", modules=["orb"], params={"warmup_bars": 0})
    assert a.detections == [] and any("30m or less" in n for n in a.notes)


# ------------------------------------------------------------------ engine-level properties
def test_unfinished_bar_is_excluded_and_reported():
    cs = bars(_up_break_rows())
    cs[-1] = cs[-1].model_copy(update={"complete": False})
    a = run(cs, ["structure"])
    assert a.bars_used == len(cs) - 1 and any("closed bars only" in n for n in a.notes)


def test_every_detection_is_fully_described():
    rng = random.Random(7)
    a = analyze(_random_walk(rng, 400), symbol="BTC/USD", timeframe=TF, asset_class="crypto",
                modules=list(MODULES), indicators=[parse_indicator("rsi")])
    assert a.detections
    for d in a.detections:
        assert d.symbol == "BTC/USD" and d.timeframe == "15m"
        assert d.detected_at.tzinfo is not None and d.formed_at <= d.detected_at
        assert d.levels and d.invalidation and d.explanation and d.params
        assert d.disclaimer == "Pattern detection, not a trading signal."
        assert d.direction in Direction and d.status in Status
        for e in d.history:
            assert e.at >= d.detected_at
    ids = [d.id for d in a.detections]
    assert len(ids) == len(set(ids))


def _random_walk(rng, n, start=T0):
    rows, p = [], 100.0
    for _ in range(n):
        o = p
        c = max(1.0, o + rng.gauss(0, 1))
        h = max(o, c) + abs(rng.gauss(0, 0.6))
        lo = min(o, c) - abs(rng.gauss(0, 0.6))
        rows.append((round(o, 2), round(h, 2), round(lo, 2), round(c, 2), rng.randint(1, 100)))
        p = c
    return bars(rows, start=start)


@settings(max_examples=25, deadline=None)
@given(st.integers(min_value=0, max_value=10_000), st.integers(min_value=120, max_value=260))
def test_no_look_ahead_prefix_results_are_stable(seed, cut):
    """Any detection known at bar `cut` must be identical (id, levels, times) when the
    analysis is run with more bars afterwards: later data can change its *status*, never
    its existence or definition."""
    cs = _random_walk(random.Random(seed), 300)
    # S/R and Fibonacci are window-dependent by design (flagged WINDOW_DEPENDENT_KINDS).
    mods = [m for m in MODULES if m not in ("support_resistance", "fibonacci")]
    full = analyze(cs, symbol="S", timeframe=TF, asset_class="crypto", modules=mods)
    part = analyze(cs[:cut], symbol="S", timeframe=TF, asset_class="crypto", modules=mods)
    horizon = cs[cut - 1].ts + TF.duration
    key = lambda d: (d.id, d.kind, d.direction, tuple(sorted(d.levels.items())),  # noqa: E731
                     d.formed_at, d.detected_at)
    known_full = {key(d) for d in full.detections if d.detected_at <= horizon}
    known_part = {key(d) for d in part.detections}
    assert known_part == known_full


def test_deterministic():
    cs = _random_walk(random.Random(3), 300)
    a1 = analyze(cs, symbol="S", timeframe=TF, asset_class="crypto", modules=list(MODULES))
    a2 = analyze(list(reversed(cs)), symbol="S", timeframe=TF, asset_class="crypto",
                 modules=list(MODULES))
    assert [d.model_dump() for d in a1.detections] == [d.model_dump() for d in a2.detections]


def test_unknown_module_rejected():
    with pytest.raises(ValueError):
        analyze([], symbol="S", timeframe=TF, asset_class="crypto", modules=["astrology"])
    assert analyze([], symbol="S", timeframe=TF, asset_class="crypto").detections == []


def test_ta_never_uses_timedelta_of_wall_clock():
    # Purity: the engine has no notion of "now"; it only sees bars.
    import inspect

    import app.ta.engine as eng
    src = inspect.getsource(eng)
    assert "datetime.now" not in src and "time.time" not in src
    _ = timedelta  # imported for fixtures


@settings(max_examples=60, deadline=None)
@given(st.integers(min_value=0, max_value=100_000))
def test_detection_ids_are_unique_on_any_series(seed):
    """Regression (found on live SOL/USD 15m): two consecutive breaks could select the same
    order-block candle and report it twice, which broke the audit upsert."""
    cs = _random_walk(random.Random(seed), 300)
    a = analyze(cs, symbol="S", timeframe=TF, asset_class="crypto", modules=list(MODULES))
    ids = [d.id for d in a.detections]
    assert len(ids) == len(set(ids))


# ---------------------------------------------------------------- audit write memo (M7)
async def test_unchanged_detections_are_not_rewritten_on_every_poll(monkeypatch) -> None:
    """Load test finding: each chart poll rewrote every detection (~80 ms for 233 rows)."""
    from datetime import UTC, datetime

    from app.services import detections as mod
    from app.ta.model import Detection

    executed: list[int] = []

    class FakeDB:
        async def __aenter__(self):  # type: ignore[no-untyped-def]
            return self

        async def __aexit__(self, *a):  # type: ignore[no-untyped-def]
            return None

        async def execute(self, stmt):  # type: ignore[no-untyped-def]
            executed.append(len(stmt.compile().params))

        async def commit(self):  # type: ignore[no-untyped-def]
            return None

    mod.forget_written()
    clock = [1000.0]
    monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
    t = datetime(2026, 12, 22, 12, tzinfo=UTC)
    base = dict(symbol="BTC/USD", timeframe="15m", kind="fair_value_gap", direction="bullish",
                formed_at=t, detected_at=t, bar_range=(t, t), status="confirmed",
                levels={"top": "2", "bottom": "1"},
                invalidation="close below 1", invalidation_level="1", explanation="gap",
                params={}, history=[])
    d1 = Detection(id="a", **base)
    d2 = Detection(id="b", **base)
    rec = lambda ds: mod.record_detections(lambda: FakeDB(), 1, ds,  # noqa: E731
                                           source="coinbase", feed_class="realtime")
    assert await rec([d1, d2]) == 2 and len(executed) == 1  # first sighting: written
    assert await rec([d1, d2]) == 2 and len(executed) == 1  # unchanged: skipped
    changed = Detection(id="b", **{**base, "status": "mitigated"})
    await rec([d1, changed])
    assert len(executed) == 2  # a status change is written at once
    clock[0] += mod.TOUCH_SECONDS
    await rec([d1, changed])
    assert len(executed) == 3  # last_seen_at refreshed after the touch interval
    mod.forget_written()
