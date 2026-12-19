"""Cross-market confirmation: does related-market evidence agree with a primary direction?

Independent of the primary signal: it receives only the primary market's symbol, direction,
timeframe and time, plus *other* markets' closed bars up to that time. It never looks at the
primary market's own bars or at how the primary detection was made (import-linter forbids
this package from importing app.ta).

States (never manufactured):
  agree                  every decisive independent group agrees
  disagree               at least two independent groups disagree and none agree
  mixed                  independent groups point both ways
  missing_data           related markets exist but none had usable data
  insufficient_evidence  no relationships, none currently holding, no decisive move,
                         or a single disagreement with no independent third source
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.intel.graph import GRAPH_VERSION, Edge, group, related
from app.intel.stats import PairStats, Series, align, move_z, pair_stats

ENGINE_VERSION = "confirm-1.0.0"
DISCLAIMER = ("Cross-market context, not a trading signal. Relationships are statistical and "
              "can break down.")
DEFAULT_PARAMS: dict[str, Any] = {
    "lookback_bars": 120,  # aligned bars used for the relationship statistics
    "min_aligned": 40,  # fewer aligned returns than this = insufficient data
    "min_corr": 0.2,  # |correlation| needed (with the expected sign) for an edge to count
    "move_bars": 5,  # bars over which the related market's move is measured
    "min_move_z": 0.5,  # |z| below this = no meaningful move (neutral)
    "max_staleness_bars": 2,  # related data must reach within this many bars of the as-of time
}


@dataclass
class Evidence:
    symbol: str
    group: str
    expected_sign: int
    mechanism: str
    state: str  # agree | disagree | neutral | not_holding | insufficient_data | missing_data
    note: str
    feed_class: str | None = None
    source: str | None = None
    stats: PairStats | None = None
    move_return: float | None = None
    move_z: float | None = None
    limitations: list[str] = field(default_factory=list)
    counted: bool = False  # True if it was its group's vote


@dataclass
class Confirmation:
    symbol: str
    timeframe: str
    direction: str
    as_of: datetime
    state: str
    summary: str
    evidence: list[Evidence]
    limitations: list[str]
    params: dict[str, Any]
    graph_version: str = GRAPH_VERSION
    engine_version: str = ENGINE_VERSION
    disclaimer: str = DISCLAIMER


@dataclass
class RelatedData:
    """Closed bars of a related market up to the as-of time (None = no source / fetch failed)."""

    series: Series | None
    source: str | None = None
    feed_class: str | None = None
    note: str | None = None  # why there is no data, if so


def _evidence(primary: Series | None, sym: str, edge: Edge, data: RelatedData, direction: int,
              as_of: datetime, step: timedelta, p: dict[str, Any]) -> Evidence:
    ev = Evidence(symbol=sym, group=group(sym), expected_sign=edge.sign, mechanism=edge.mechanism,
                  state="missing_data", note="", feed_class=data.feed_class, source=data.source)
    if edge.overlap:
        ev.limitations.append(f"Partial overlap: {edge.overlap}.")
    if data.feed_class == "delayed":
        ev.limitations.append(f"{sym} data is delayed.")
    if not data.series:
        ev.note = data.note or "No data available for this market."
        return ev
    bars = [(t, v) for t, v in data.series if t + step <= as_of]  # closed by the as-of time
    if not bars:
        ev.note = "No closed bars before the as-of time."
        return ev
    if as_of - (bars[-1][0] + step) > step * p["max_staleness_bars"]:
        ev.note = (f"Latest bar ({bars[-1][0]:%Y-%m-%d %H:%M} UTC) is too old to describe the "
                   "market at the as-of time.")
        return ev
    if primary is None:
        ev.state = "insufficient_data"
        ev.note = "Primary market's history unavailable for statistics."
        return ev
    ts, a, b = align([(t, v) for t, v in primary if t + step <= as_of], bars)
    ts, a, b = ts[-p["lookback_bars"]:], a[-p["lookback_bars"]:], b[-p["lookback_bars"]:]
    if len(ts) - 1 < p["min_aligned"]:
        ev.state = "insufficient_data"
        ev.note = f"Only {max(len(ts) - 1, 0)} aligned returns (need {p['min_aligned']})."
        return ev
    st = pair_stats(ts, a, b, edge.sign, p["min_corr"])
    ev.stats = st
    if st.correlation is None or st.correlation * edge.sign < p["min_corr"]:
        ev.state = "not_holding"
        c = "n/a" if st.correlation is None else f"{st.correlation:+.2f}"
        ev.note = (f"Relationship not holding: correlation {c} over {st.n} returns; expected "
                   f"{'positive' if edge.sign > 0 else 'negative'} with |r| >= {p['min_corr']}.")
        return ev
    if not st.stable:
        ev.limitations.append("Correlation unstable across sub-windows of the lookback.")
    ret, z = move_z([v for _, v in bars], p["move_bars"])
    ev.move_return, ev.move_z = ret, z
    if z is None or abs(z) < p["min_move_z"]:
        ev.state = "neutral"
        ev.note = (f"No meaningful move over the last {p['move_bars']} bars "
                   f"(z={'n/a' if z is None else f'{z:+.2f}'}).")
        return ev
    implied = (1 if z > 0 else -1) * edge.sign
    ev.state = "agree" if implied == direction else "disagree"
    ev.note = (f"{sym} {'rose' if (ret or 0) > 0 else 'fell'} {abs(ret or 0) * 100:.2f}% over "
               f"{p['move_bars']} bars (z={z:+.2f}); with a "
               f"{'positive' if edge.sign > 0 else 'negative'} relationship "
               f"(r={st.correlation:+.2f}, n={st.n}) this "
               f"{'supports' if ev.state == 'agree' else 'contradicts'} the "
               f"{'bullish' if direction > 0 else 'bearish'} case.")
    return ev


def relationship_table(*, symbol: str, step: timedelta, as_of: datetime,
                       primary: Series | None, related_data: dict[str, RelatedData],
                       params: dict[str, Any] | None = None) -> list[Evidence]:
    """Current statistics for every relationship of `symbol` (no direction, no verdict).
    state: holding | not_holding | insufficient_data | missing_data."""
    p = {**DEFAULT_PARAMS, **(params or {}), "min_move_z": float("inf")}
    out = []
    for sym, edge in related(symbol):
        ev = _evidence(primary, sym, edge, related_data.get(sym, RelatedData(None)), 1, as_of,
                       step, p)
        if ev.state == "neutral":  # statistics computed and the relationship holds
            ev.state, ev.note = "holding", (
                f"r={ev.stats.correlation:+.2f} over {ev.stats.n} returns"  # type: ignore[union-attr]
                f"{'' if ev.stats.stable else ' (unstable across sub-windows)'}.")  # type: ignore[union-attr]
        out.append(ev)
    return out


def confirm(*, symbol: str, timeframe: str, step: timedelta, direction: str, as_of: datetime,
            primary: Series | None, related_data: dict[str, RelatedData],
            params: dict[str, Any] | None = None) -> Confirmation:
    """`primary` is used only to measure each relationship's statistics, never to judge the
    primary market's own move."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    if direction not in ("bullish", "bearish"):
        return Confirmation(symbol, timeframe, direction, as_of, "insufficient_evidence",
                            "Only a bullish or bearish case can be confirmed.", [], [], p)
    d = 1 if direction == "bullish" else -1
    evidence = [_evidence(primary, sym, edge, related_data.get(sym, RelatedData(None)), d, as_of,
                          step, p) for sym, edge in related(symbol)]
    # One vote per independence group: its decisive member with the strongest correlation.
    votes: dict[str, Evidence] = {}
    for ev in evidence:
        if ev.state not in ("agree", "disagree"):
            continue
        cur = votes.get(ev.group)
        if cur is None or abs(ev.stats.correlation or 0) > abs(cur.stats.correlation or 0):  # type: ignore[union-attr]
            votes[ev.group] = ev
    for ev in votes.values():
        ev.counted = True
    agree = [v for v in votes.values() if v.state == "agree"]
    disagree = [v for v in votes.values() if v.state == "disagree"]

    limitations: list[str] = []
    if not evidence:
        state, summary = "insufficient_evidence", f"No related markets are defined for {symbol}."
    elif not votes:
        usable = [e for e in evidence if e.state in ("neutral", "not_holding")]
        if not usable and all(e.state in ("missing_data", "insufficient_data") for e in evidence):
            state = "missing_data"
            summary = f"None of the {len(evidence)} related markets had usable data."
        else:
            state = "insufficient_evidence"
            summary = ("Related markets show no decisive move, or their relationships are not "
                       "holding right now.")
    elif agree and disagree:
        state = "mixed"
        summary = (f"{len(agree)} independent market group(s) agree and {len(disagree)} "
                   "disagree.")
    elif agree:
        state = "agree"
        summary = f"{len(agree)} independent market group(s) agree; none disagree."
        if len(agree) == 1:
            limitations.append("Agreement rests on a single independent market.")
    elif len(disagree) >= 2:
        state = "disagree"
        summary = f"{len(disagree)} independent market groups disagree; none agree."
    else:
        state = "insufficient_evidence"
        summary = ("One related market disagrees and no independent third market gives a "
                   "decisive reading.")
    for ev in evidence:
        if ev.counted:
            limitations.extend(f"{ev.symbol}: {lim}" for lim in ev.limitations)
    missing = [e.symbol for e in evidence if e.state == "missing_data"]
    if missing:
        limitations.append(f"No usable data for: {', '.join(missing)}.")
    return Confirmation(symbol=symbol, timeframe=timeframe, direction=direction, as_of=as_of,
                        state=state, summary=summary, evidence=evidence,
                        limitations=limitations, params=p)
