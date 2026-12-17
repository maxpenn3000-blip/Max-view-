from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.alerts import Observation, crosses, observe, reference_price
from app.domain import FeedClass, Provenance, Quote


def q(last=None, bid=None, ask=None, feed=FeedClass.REALTIME, source="coinbase", delay=0):
    return Quote(symbol="X", last=last, bid=bid, ask=ask, provenance=Provenance(
        source=source, feed_class=feed, delay_seconds=delay, as_of=datetime.now(UTC)))


def test_reference_price_prefers_last_then_mid():
    assert reference_price(q(last=D(10), bid=D(9), ask=D(11))) == D(10)
    assert reference_price(q(bid=D("1.1000"), ask=D("1.1002"))) == D("1.1001")
    assert reference_price(q(bid=D(1))) is None


def test_only_real_feeds_are_observed():
    assert observe(q(last=D(1), feed=FeedClass.SIMULATED)) is None
    assert observe(q(last=D(1), feed=FeedClass.HISTORICAL)) is None
    assert observe(q(last=D(1), feed=FeedClass.DELAYED, delay=900)) == Observation("coinbase", D(1))


def test_crossing_rules():
    o = lambda p, s="coinbase": Observation(s, D(p))  # noqa: E731
    assert crosses("above", D(100), o(99), o(100))
    assert crosses("above", D(100), o(99), o(101))
    assert not crosses("above", D(100), o(100), o(101))  # already above: no new crossing
    assert not crosses("above", D(100), None, o(150))  # first observation never fires
    assert not crosses("above", D(100), o(99, "coinbase"), o(101, "kraken"))  # source switch
    assert crosses("below", D(100), o(101), o(100))
    assert not crosses("below", D(100), o(99), o(98))
    with pytest.raises(ValueError):
        crosses("sideways", D(1), o(1), o(2))


@given(st.lists(st.decimals(min_value=1, max_value=200, places=2), min_size=2, max_size=50),
       st.decimals(min_value=1, max_value=200, places=2))
def test_above_fires_iff_a_step_goes_from_below_to_at_or_above(prices, level):
    obs = [Observation("s", p) for p in prices]
    fired = [crosses("above", level, a, b) for a, b in zip(obs, obs[1:], strict=False)]
    expected = [a.price < level <= b.price for a, b in zip(obs, obs[1:], strict=False)]
    assert fired == expected
