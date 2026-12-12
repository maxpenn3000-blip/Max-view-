from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.domain import Candle, FeedClass, Provenance, Quote, Timeframe

NOW = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)


def prov(**kw):
    base = {"source": "oanda", "feed_class": FeedClass.REALTIME, "as_of": NOW}
    return Provenance(**(base | kw))


def test_delayed_data_must_state_its_delay():
    with pytest.raises(ValidationError, match="delay_seconds"):
        prov(feed_class=FeedClass.DELAYED, delay_seconds=0)
    assert prov(feed_class=FeedClass.DELAYED, delay_seconds=900).delay_seconds == 900


def test_realtime_cannot_carry_a_delay():
    with pytest.raises(ValidationError, match="realtime"):
        prov(delay_seconds=60)


def test_naive_timestamps_rejected():
    with pytest.raises(ValidationError, match="timezone"):
        prov(as_of=datetime(2026, 1, 1))  # noqa: DTZ001


def test_source_required():
    with pytest.raises(ValidationError):
        prov(source="")


def test_all_four_feed_classes_exist():
    assert {f.value for f in FeedClass} == {"realtime", "delayed", "historical", "simulated"}


def test_timeframes_cover_spec():
    assert [t.value for t in Timeframe] == ["1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W"]
    assert Timeframe.H4.duration.total_seconds() == 4 * 3600


prices = st.decimals(min_value=Decimal("0.0001"), max_value=Decimal("100000"), places=4)


@given(o=prices, c=prices, up=prices, down=prices)
def test_valid_candles_accepted(o, c, up, down):
    hi = max(o, c) + up
    lo = max(Decimal("0"), min(o, c) - down)
    k = Candle(ts=NOW, open=o, high=hi, low=lo, close=c, volume=Decimal(1))
    assert k.low <= min(k.open, k.close) <= max(k.open, k.close) <= k.high


@given(o=prices, c=prices)
def test_high_below_body_rejected(o, c):
    with pytest.raises(ValidationError):
        Candle(ts=NOW, open=o, high=min(o, c) - Decimal("0.0001"), low=Decimal(0), close=c)


def test_spot_fx_candle_may_have_no_volume():
    assert Candle(ts=NOW, open=1, high=2, low=1, close=2).volume is None


def test_quote_rules():
    with pytest.raises(ValidationError, match="at least one"):
        Quote(symbol="X", provenance=prov())
    with pytest.raises(ValidationError, match="bid cannot exceed ask"):
        Quote(symbol="X", bid=Decimal(2), ask=Decimal(1), provenance=prov())
    assert Quote(symbol="X", last=Decimal(1), provenance=prov()).last == 1
