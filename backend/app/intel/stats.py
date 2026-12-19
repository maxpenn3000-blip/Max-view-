"""Return statistics between two markets. Every figure carries its sample size."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

Series = list[tuple[datetime, float]]  # (bar open time, close), ascending


def align(a: Series, b: Series) -> tuple[list[datetime], list[float], list[float]]:
    """Inner join on bar time: only bars both markets actually have."""
    bm = dict(b)
    ts, xa, xb = [], [], []
    for t, v in a:
        if t in bm:
            ts.append(t)
            xa.append(v)
            xb.append(bm[t])
    return ts, xa, xb


def log_returns(x: list[float]) -> list[float]:
    return [math.log(x[i] / x[i - 1]) for i in range(1, len(x)) if x[i - 1] > 0 and x[i] > 0]


def _mean(x: list[float]) -> float:
    return sum(x) / len(x)


def corr(x: list[float], y: list[float]) -> float | None:
    n = len(x)
    if n < 3 or n != len(y):
        return None
    mx, my = _mean(x), _mean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def beta(x: list[float], y: list[float]) -> float | None:
    """Sensitivity of y to x (cov / var of x)."""
    n = len(x)
    if n < 3:
        return None
    mx, my = _mean(x), _mean(y)
    sxx = sum((a - mx) ** 2 for a in x)
    if sxx == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / sxx


def lead_lag(x: list[float], y: list[float], max_lag: int = 3) -> tuple[int, float | None]:
    """Lag k maximising |corr(x_t, y_{t+k})|. k > 0: x leads y; k < 0: y leads x."""
    best: tuple[int, float | None] = (0, corr(x, y))
    for k in range(-max_lag, max_lag + 1):
        if k == 0:
            continue
        xs, ys = (x[:-k], y[k:]) if k > 0 else (x[-k:], y[:k])
        c = corr(xs, ys)
        if c is not None and (best[1] is None or abs(c) > abs(best[1]) + 1e-12):
            best = (k, c)
    return best


@dataclass
class PairStats:
    n: int  # aligned returns used
    window_start: datetime | None
    window_end: datetime | None
    correlation: float | None
    beta: float | None
    lead_lag: int
    lead_lag_corr: float | None
    chunk_correlations: list[float | None]  # same statistic on 3 consecutive sub-windows
    stable: bool  # every sub-window has the expected sign and |corr| >= min_corr


def pair_stats(ts: list[datetime], a: list[float], b: list[float], expected_sign: int,
               min_corr: float) -> PairStats:
    ra, rb = log_returns(a), log_returns(b)
    n = min(len(ra), len(rb))
    ra, rb = ra[:n], rb[:n]
    c = corr(ra, rb)
    k, kc = lead_lag(ra, rb)
    chunks: list[float | None] = []
    size = n // 3
    for i in range(3):
        chunks.append(corr(ra[i * size:(i + 1) * size], rb[i * size:(i + 1) * size]) if size >= 5
                      else None)
    stable = all(x is not None and x * expected_sign >= min_corr for x in chunks)
    return PairStats(n=n, window_start=ts[0] if ts else None, window_end=ts[-1] if ts else None,
                     correlation=c, beta=beta(ra, rb), lead_lag=k, lead_lag_corr=kc,
                     chunk_correlations=chunks, stable=stable)


def move_z(closes: list[float], k: int) -> tuple[float | None, float | None]:
    """Return over the last k bars and its z-score against the series' own k-bar volatility."""
    if len(closes) < k + 10:
        return None, None
    r = log_returns(closes)
    m = _mean(r)
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) if len(r) > 1 else 0.0
    ret = math.log(closes[-1] / closes[-1 - k])
    if sd == 0:
        return ret, None
    return ret, ret / (sd * math.sqrt(k))
