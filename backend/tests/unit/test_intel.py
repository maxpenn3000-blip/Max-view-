"""Cross-market confirmation engine: graph integrity, statistics, and the verdict rules."""

from __future__ import annotations

import math
import random
from datetime import UTC, datetime, timedelta

import pytest

from app.catalog.seed import SEED
from app.intel.confirm import RelatedData, confirm
from app.intel.graph import EDGES, GRAPH_VERSION, group, related
from app.intel.stats import align, beta, corr, lead_lag, log_returns, move_z, pair_stats

STEP = timedelta(minutes=15)
T0 = datetime(2026, 12, 1, tzinfo=UTC)


def series(rets: list[float], start: float = 100.0):
    out, p = [], start
    for i, r in enumerate(rets):
        p *= math.exp(r)
        out.append((T0 + i * STEP, p))
    return out


def factor_world(seed=1, n=200, end_move=0.0, noise=0.3):
    """BTC, ETH, SOL driven by one factor; the last 5 bars add `end_move` per bar."""
    rng = random.Random(seed)
    f = [rng.gauss(0, 0.01) for _ in range(n)]
    for i in range(n - 5, n):
        f[i] += end_move
    mk = lambda: series([x + rng.gauss(0, 0.01 * noise) for x in f])  # noqa: E731
    return mk(), mk(), mk()


def run(direction, primary, data, symbol="BTC/USD", as_of=None, **params):
    as_of = as_of or primary[-1][0] + STEP
    return confirm(symbol=symbol, timeframe="15m", step=STEP, direction=direction, as_of=as_of,
                   primary=primary, related_data=data, params=params or None)


# ------------------------------------------------------------------ graph
def test_graph_edges_are_well_formed_and_reference_catalog_instruments():
    symbols = {s.symbol for s in SEED}
    assert GRAPH_VERSION
    for e in EDGES:
        assert e.sign in (1, -1) and e.mechanism
        assert e.a in symbols and e.b in symbols, e
        assert group(e.a) != group(e.b), f"same-exposure edge {e}"
    assert len({(e.a, e.b) for e in EDGES}) == len(EDGES)


def test_same_exposure_never_confirms():
    rel = {s for s, _ in related("NG1!")}
    assert "UNG" not in rel and "NATGAS" not in rel
    assert {"EQT", "RRC", "AR"} <= rel  # inherited from UNG's edges
    assert "GLD" not in {s for s, _ in related("GOLD")}
    assert "SPY" not in {s for s, _ in related("ES1!")}


# ------------------------------------------------------------------ statistics
def test_statistics():
    x = [0.01, -0.02, 0.03, 0.0, -0.01, 0.02]
    assert corr(x, x) == pytest.approx(1)
    assert corr(x, [-v for v in x]) == pytest.approx(-1)
    assert beta(x, [2 * v for v in x]) == pytest.approx(2)
    rng = random.Random(4)
    a = [rng.gauss(0, 1) for _ in range(200)]
    b = [0.0, 0.0] + a[:-2]  # b follows a by two bars
    assert lead_lag(a, b)[0] == 2
    s1 = [(T0, 1.0), (T0 + STEP, 2.0)]
    s2 = [(T0 + STEP, 5.0), (T0 + 2 * STEP, 6.0)]
    assert align(s1, s2) == ([T0 + STEP], [2.0], [5.0])
    assert log_returns([1, math.e]) == [pytest.approx(1)]
    ret, z = move_z([100 * math.exp(0.001 * (i % 2)) for i in range(40)] + [110], 1)
    assert ret > 0 and z > 3


def test_pair_stats_reports_sample_and_stability():
    btc, eth, _ = factor_world()
    ts, a, b = align(btc, eth)
    st = pair_stats(ts, a, b, +1, 0.2)
    assert st.n == len(ts) - 1 and st.correlation > 0.8 and st.stable
    assert len(st.chunk_correlations) == 3


# ------------------------------------------------------------------ verdicts
def test_agree_when_independent_markets_move_with_the_case():
    btc, eth, sol = factor_world(end_move=0.02)
    res = run("bullish", btc, {"ETH/USD": RelatedData(eth, "coinbase", "realtime"),
                               "SOL/USD": RelatedData(sol, "coinbase", "realtime")})
    assert res.state == "agree"
    counted = [e for e in res.evidence if e.counted]
    assert {e.symbol for e in counted} == {"ETH/USD", "SOL/USD"}
    assert all(e.stats.n >= 40 and e.stats.correlation > 0.2 for e in counted)
    assert "supports the bullish case" in counted[0].note


def test_disagree_needs_two_independent_markets():
    btc, eth, sol = factor_world(end_move=0.02)
    both = {"ETH/USD": RelatedData(eth), "SOL/USD": RelatedData(sol)}
    assert run("bearish", btc, both).state == "disagree"
    # a single disagreeing market with no independent third source is not a verdict
    one = run("bearish", btc, {"ETH/USD": RelatedData(eth)})
    assert one.state == "insufficient_evidence"


def test_mixed_when_groups_point_both_ways():
    rng = random.Random(9)
    f = [rng.gauss(0, 0.01) for _ in range(200)]
    mk = lambda tail: series([x + rng.gauss(0, 0.002) for x in f[:-5]] + tail)  # noqa: E731
    btc = mk([0.0] * 5)
    eth = mk([0.02] * 5)
    sol = mk([-0.02] * 5)
    res = run("bullish", btc, {"ETH/USD": RelatedData(eth), "SOL/USD": RelatedData(sol)})
    assert res.state == "mixed"


def test_missing_data_is_reported_not_guessed():
    btc, _, _ = factor_world()
    res = run("bullish", btc, {})
    assert res.state == "missing_data"
    assert all(e.state == "missing_data" for e in res.evidence)
    assert any("No usable data" in lim for lim in res.limitations)


def test_relationship_not_holding_is_not_counted():
    btc, _, _ = factor_world(seed=1, end_move=0.02)
    unrelated, _, _ = factor_world(seed=99, end_move=0.02)  # different factor
    res = run("bullish", btc, {"ETH/USD": RelatedData(unrelated)})
    eth = next(e for e in res.evidence if e.symbol == "ETH/USD")
    assert eth.state == "not_holding" and not eth.counted
    assert res.state == "insufficient_evidence"


def test_no_meaningful_move_is_neutral():
    btc, eth, sol = factor_world(end_move=0.0, seed=3)
    res = run("bullish", btc, {"ETH/USD": RelatedData(eth), "SOL/USD": RelatedData(sol)},
              min_move_z=50)
    assert res.state == "insufficient_evidence"
    assert {e.state for e in res.evidence if e.symbol in ("ETH/USD", "SOL/USD")} == {"neutral"}


def test_no_look_ahead_bars_after_as_of_are_ignored():
    btc, eth, sol = factor_world(end_move=0.02)
    as_of = btc[-1][0] + STEP
    later = [(as_of + i * STEP, 1.0) for i in range(10)]  # a crash after the as-of time
    a = run("bullish", btc, {"ETH/USD": RelatedData(eth), "SOL/USD": RelatedData(sol)}, as_of=as_of)
    b = run("bullish", btc + later, {"ETH/USD": RelatedData(eth + later),
                                     "SOL/USD": RelatedData(sol + later)}, as_of=as_of)
    assert a.state == b.state == "agree"
    assert [e.move_z for e in a.evidence] == [e.move_z for e in b.evidence]


def test_stale_related_data_is_missing():
    btc, eth, _ = factor_world(end_move=0.02)
    as_of = btc[-1][0] + 20 * STEP
    res = run("bullish", btc, {"ETH/USD": RelatedData(eth)}, as_of=as_of)
    ev = next(e for e in res.evidence if e.symbol == "ETH/USD")
    assert ev.state == "missing_data" and "too old" in ev.note


def test_neutral_direction_and_unknown_market():
    btc, eth, _ = factor_world()
    assert run("neutral", btc, {"ETH/USD": RelatedData(eth)}).state == "insufficient_evidence"
    assert run("bullish", btc, {}, symbol="NOPE").state == "insufficient_evidence"


def test_overlap_and_delay_are_listed_as_limitations():
    rng = random.Random(5)
    f = [rng.gauss(0, 0.01) for _ in range(200)]
    for i in range(195, 200):
        f[i] += 0.02
    qqq = series([x + rng.gauss(0, 0.002) for x in f])
    aapl = series([x + rng.gauss(0, 0.002) for x in f])
    res = run("bullish", qqq, {"AAPL": RelatedData(aapl, "alpaca", "delayed")}, symbol="QQQ")
    assert res.state == "agree"
    assert any("constituent" in lim for lim in res.limitations)
    assert any("delayed" in lim for lim in res.limitations)
    assert any("single independent market" in lim for lim in res.limitations)
