from datetime import UTC, datetime, timedelta
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from app.domain import Candle, Timeframe
from app.marketdata.aggregate import aggregate_candles
from app.marketdata.timeframes import bucket_start, divides, plan_source_timeframe

T0 = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)  # a Monday


def bar(i: int, tf: Timeframe, o, h, lo, c, v=1, complete=True) -> Candle:
    return Candle(ts=T0 + i * tf.duration, open=Decimal(o), high=Decimal(h), low=Decimal(lo),
                  close=Decimal(c), volume=None if v is None else Decimal(v), complete=complete)


def test_bucket_alignment():
    ts = datetime(2026, 12, 17, 13, 47, tzinfo=UTC)  # Thursday
    assert bucket_start(ts, Timeframe.M15) == ts.replace(minute=45)
    assert bucket_start(ts, Timeframe.H4) == ts.replace(hour=12, minute=0)
    assert bucket_start(ts, Timeframe.D1) == ts.replace(hour=0, minute=0)
    assert bucket_start(ts, Timeframe.W1) == datetime(2026, 12, 14, tzinfo=UTC)  # Monday


def test_plan_prefers_native_then_largest_divisor():
    coinbase = frozenset({Timeframe.M1, Timeframe.M5, Timeframe.M15, Timeframe.H1, Timeframe.D1})
    assert plan_source_timeframe(Timeframe.M15, coinbase) is Timeframe.M15
    assert plan_source_timeframe(Timeframe.M30, coinbase) is Timeframe.M15
    assert plan_source_timeframe(Timeframe.H4, coinbase) is Timeframe.H1
    assert plan_source_timeframe(Timeframe.W1, coinbase) is Timeframe.D1
    assert plan_source_timeframe(Timeframe.M1, frozenset({Timeframe.D1})) is None
    assert divides(Timeframe.H4, Timeframe.W1) and not divides(Timeframe.M30, Timeframe.M15)


def test_aggregate_ohlcv():
    src = [bar(0, Timeframe.M15, 10, 12, 9, 11, 2), bar(1, Timeframe.M15, 11, 15, 10, 14, 3),
           bar(2, Timeframe.M15, 14, 14, 8, 9, 1), bar(3, Timeframe.M15, 9, 10, 9, 10, 4)]
    out = aggregate_candles(src, Timeframe.M30, now=T0 + timedelta(days=1))
    assert [(c.open, c.high, c.low, c.close, c.volume) for c in out] == [
        (10, 15, 9, 14, 5), (14, 14, 8, 10, 5)]
    assert all(c.complete for c in out)


def test_aggregate_marks_unfinished_buckets_incomplete():
    src = [bar(0, Timeframe.H1, 1, 2, 1, 2), bar(1, Timeframe.H1, 2, 3, 2, 3, complete=False)]
    out = aggregate_candles(src, Timeframe.H4, now=T0 + timedelta(hours=1, minutes=30))
    assert len(out) == 1 and not out[0].complete


def test_missing_volume_is_not_invented():
    src = [bar(0, Timeframe.H1, 1, 2, 1, 2, None), bar(1, Timeframe.H1, 2, 3, 2, 3, 5)]
    assert aggregate_candles(src, Timeframe.H4, now=T0 + timedelta(days=1))[0].volume is None


def test_empty_buckets_stay_empty():
    src = [bar(0, Timeframe.H1, 1, 2, 1, 2), bar(9, Timeframe.H1, 2, 3, 2, 3)]  # hours 0 and 9
    out = aggregate_candles(src, Timeframe.H4, now=T0 + timedelta(days=1))
    assert [c.ts.hour for c in out] == [0, 8]  # no bucket at 04:00 is synthesised


prices = st.integers(min_value=1, max_value=10_000)


@given(st.lists(st.tuples(prices, prices, prices, prices), min_size=1, max_size=60))
def test_aggregation_preserves_invariants(rows):
    src = []
    for i, (a, b, c, d) in enumerate(rows):
        o, cl = a, b
        src.append(bar(i, Timeframe.M5, o, max(o, cl, c), min(o, cl, d), cl, a))
    out = aggregate_candles(src, Timeframe.H1, now=T0 + timedelta(days=2))
    assert sum(c.volume for c in out) == sum(s.volume for s in src)
    assert max(c.high for c in out) == max(s.high for s in src)
    assert min(c.low for c in out) == min(s.low for s in src)
    assert out[0].open == src[0].open and out[-1].close == src[-1].close
