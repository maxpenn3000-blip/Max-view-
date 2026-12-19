"""Indicators. Inputs are closed-bar series; outputs are aligned lists with None during
warm-up (never back-filled). Definitions follow the standard published formulas:

* SMA(n): arithmetic mean of the last n closes.
* EMA(n): alpha = 2/(n+1), seeded with SMA(n) of the first n values.
* RSI(n): Wilder smoothing (alpha = 1/n) of gains/losses, seeded with simple means.
* MACD(f, s, sig): EMA(f) - EMA(s); signal = EMA(sig) of MACD; histogram = MACD - signal.
* ATR(n): Wilder smoothing of true range, seeded with the mean of the first n TRs.
* Relative volume(n): volume / SMA(volume, n) of the *preceding* n bars.
"""

from __future__ import annotations

from collections.abc import Sequence

Series = list[float | None]


def sma(xs: Sequence[float], n: int) -> Series:
    if n < 1:
        raise ValueError("period must be >= 1")
    out: Series = [None] * len(xs)
    s = 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(xs: Sequence[float | None], n: int) -> Series:
    if n < 1:
        raise ValueError("period must be >= 1")
    out: Series = [None] * len(xs)
    alpha = 2 / (n + 1)
    seed: list[float] = []
    prev: float | None = None
    for i, x in enumerate(xs):
        if x is None:
            continue
        if prev is None:
            seed.append(x)
            if len(seed) == n:
                prev = sum(seed) / n
                out[i] = prev
            continue
        prev = alpha * x + (1 - alpha) * prev
        out[i] = prev
    return out


def _wilder(values: Sequence[float], n: int, start: int) -> Series:
    """Wilder-smoothed average of ``values`` where values[start:] are valid."""
    out: Series = [None] * len(values)
    if len(values) - start < n:
        return out
    avg = sum(values[start:start + n]) / n
    out[start + n - 1] = avg
    for i in range(start + n, len(values)):
        avg = (avg * (n - 1) + values[i]) / n
        out[i] = avg
    return out


def rsi(closes: Sequence[float], n: int = 14) -> Series:
    out: Series = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = [0.0] + [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [0.0] + [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    ag, al = _wilder(gains, n, 1), _wilder(losses, n, 1)
    for i in range(len(closes)):
        g, lo = ag[i], al[i]
        if g is None or lo is None:
            continue
        out[i] = 100.0 if lo == 0 and g > 0 else 50.0 if lo == 0 else 100 - 100 / (1 + g / lo)
    return out


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
         ) -> tuple[Series, Series, Series]:
    if fast >= slow:
        raise ValueError("fast period must be shorter than slow period")
    ef, es = ema(closes, fast), ema(closes, slow)
    line: Series = [None if a is None or b is None else a - b for a, b in zip(ef, es, strict=True)]
    sig = ema(line, signal)
    hist: Series = [None if a is None or b is None else a - b
                    for a, b in zip(line, sig, strict=True)]
    return line, sig, hist


def true_range(high: Sequence[float], low: Sequence[float], close: Sequence[float]) -> list[float]:
    tr = []
    for i in range(len(high)):
        if i == 0:
            tr.append(high[0] - low[0])
        else:
            pc = close[i - 1]
            tr.append(max(high[i] - low[i], abs(high[i] - pc), abs(low[i] - pc)))
    return tr


def atr(high: Sequence[float], low: Sequence[float], close: Sequence[float], n: int = 14) -> Series:
    # TR of bar 0 has no previous close; start the average at bar 1 so every TR is "true".
    return _wilder(true_range(high, low, close), n, 1)


def relative_volume(volume: Sequence[float], n: int = 20) -> Series:
    out: Series = [None] * len(volume)
    for i in range(n, len(volume)):
        base = sum(volume[i - n:i]) / n
        out[i] = volume[i] / base if base > 0 else None
    return out
