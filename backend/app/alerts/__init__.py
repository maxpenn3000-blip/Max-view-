"""Price-alert rules (pure). No I/O here: the worker feeds observations in.

An alert is a *crossing*: "above" fires when the reference price moves from below the
level to at/above it between two consecutive real quotes from the same source.
It never fires on the first observation, on simulated/historical data, or when the
source changes (prices from two venues are not one continuous series).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.domain import FeedClass, Quote

TRIGGERING_FEEDS = frozenset({FeedClass.REALTIME, FeedClass.DELAYED})


@dataclass(frozen=True)
class Observation:
    source: str
    price: Decimal


def reference_price(q: Quote) -> Decimal | None:
    """Last trade if reported, else bid/ask midpoint (FX has no last trade)."""
    if q.last is not None:
        return q.last
    if q.bid is not None and q.ask is not None:
        return (q.bid + q.ask) / 2
    return None


def observe(q: Quote) -> Observation | None:
    if q.provenance.feed_class not in TRIGGERING_FEEDS:
        return None
    p = reference_price(q)
    return None if p is None else Observation(q.provenance.source, p)


def crosses(direction: str, level: Decimal, prev: Observation | None,
            new: Observation) -> bool:
    if prev is None or prev.source != new.source:
        return False
    if direction == "above":
        return prev.price < level <= new.price
    if direction == "below":
        return prev.price > level >= new.price
    raise ValueError(f"unknown direction {direction!r}")
