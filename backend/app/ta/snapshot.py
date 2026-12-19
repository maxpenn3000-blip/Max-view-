"""Per-instrument market snapshot metrics for the heatmap and screener (pure).

Computed from daily bars. The latest bar may still be forming: it supplies the *last price*
(labelled with its time), while every statistic (RSI, ATR, moving averages, ranges, volume)
uses closed bars only.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.domain import Candle
from app.ta import indicators as ind


def _pct(a: float, b: float | None) -> float | None:
    return None if b is None or b == 0 else (a / b - 1.0) * 100.0


def _close_at_or_before(closed: list[Candle], t: datetime) -> float | None:
    for c in reversed(closed):
        if c.ts <= t:
            return float(c.close)
    return None


def daily_metrics(bars: list[Candle], *, has_ohlc: bool = True) -> dict[str, Any]:
    """`has_ohlc=False` for line series (one value per day): range-based metrics are None."""
    if not bars:
        return {"bars": 0}
    bars = sorted(bars, key=lambda c: c.ts)
    last_bar = bars[-1]
    closed = [c for c in bars if c.complete]
    last = float(last_bar.close)
    prev = closed[-1] if last_bar.complete is False else (closed[-2] if len(closed) > 1 else None)
    closes = [float(c.close) for c in closed]
    out: dict[str, Any] = {
        "bars": len(closed),
        "last": last,
        "last_time": last_bar.ts.isoformat(),
        "last_bar_complete": last_bar.complete,
        "chg_1d": _pct(last, float(prev.close) if prev else None),
        "chg_1w": _pct(last, _close_at_or_before(closed, last_bar.ts - timedelta(days=7))),
        "chg_1m": _pct(last, _close_at_or_before(closed, last_bar.ts - timedelta(days=30))),
    }
    rsi = ind.rsi(closes, 14) if closes else []
    out["rsi14"] = rsi[-1] if rsi else None
    for n in (50, 200):
        sma = ind.sma(closes, n) if closes else []
        out[f"dist_sma{n}"] = _pct(last, sma[-1]) if sma and sma[-1] else None
    if has_ohlc and closed:
        atr = ind.atr([float(c.high) for c in closed], [float(c.low) for c in closed], closes, 14)
        out["atr_pct"] = atr[-1] / closes[-1] * 100 if atr and atr[-1] is not None else None
        window = closed[-21:-1] if len(closed) > 20 else []
        if window:
            hi = max(float(c.high) for c in window)
            lo = min(float(c.low) for c in window)
            out["high_20d"], out["low_20d"] = hi, lo
            out["from_high_20d"] = _pct(last, hi)
            out["new_high_20d"] = last > hi
            out["new_low_20d"] = last < lo
    else:
        out["atr_pct"] = None
    vols = [c.volume for c in closed]
    if closed and all(v is not None for v in vols[-21:]) and len(closed) > 20:
        v = [float(x) for x in vols]  # type: ignore[arg-type]
        base = sum(v[-21:-1]) / 20
        out["rvol"] = v[-1] / base if base > 0 else None
        out["dollar_volume"] = sum(v[i] * closes[i] for i in range(-20, 0)) / 20
    else:
        out["rvol"] = None
        out["dollar_volume"] = None
    return out
