"""Fair value gaps, equal highs/lows, support/resistance, Fibonacci, volume spikes.

Definitions:

* **Fair value gap** (3 bars a, b, c): bullish when low[c] > high[a], the gap being
  high[a]..low[c]; bearish when high[c] < low[a]. Kept only if the gap is at least
  ``fvg_min_atr`` x ATR at bar c. *Mitigated* when price later trades into the gap;
  *invalidated* when a bar closes beyond its far side.
* **Equal highs/lows**: two confirmed swing highs (lows) within ``eq_tol_atr`` x ATR of each
  other with no higher high (lower low) between them, a pool of resting liquidity.
  *Mitigated* when price later trades beyond the pool.
* **Support/resistance**: confirmed swing prices clustered within ``sr_tol_atr`` x the median
  ATR; a cluster with at least ``sr_min_touches`` swings is a level (mean of its swings).
* **Fibonacci retracement**: of the most recent swing leg at least ``fib_min_atr`` x ATR
  long; *invalidated* by a close beyond the leg's origin.
* **Volume spike**: volume at least ``vol_spike_rvol`` x the mean of the previous
  ``vol_lookback`` bars.
"""

from __future__ import annotations

import statistics
from decimal import Decimal

from app.ta.model import Detection, Direction, Kind, Status, make_id
from app.ta.series import Bars
from app.ta.structure import Swing

Atr = list[float | None]
FIB_RATIOS = (Decimal("0"), Decimal("0.236"), Decimal("0.382"), Decimal("0.5"),
              Decimal("0.618"), Decimal("0.786"), Decimal("1"))


def fair_value_gaps(b: Bars, atr: Atr, symbol: str, params: dict) -> list[Detection]:
    out = []
    k_min = params["fvg_min_atr"]
    for c in range(2, len(b)):
        a = c - 2
        a_c = atr[c]
        if a_c is None:
            continue
        for up in (True, False):
            if up and b.low[c] > b.high[a]:
                bottom, top = b.high[a], b.low[c]
            elif not up and b.high[c] < b.low[a]:
                bottom, top = b.high[c], b.low[a]
            else:
                continue
            size = float(top - bottom)
            if size < k_min * a_c:
                continue
            d = Direction.BULLISH if up else Direction.BEARISH
            det = Detection(
                id=make_id(Kind.FVG, symbol, b.tf.value, b.ts[a], d), kind=Kind.FVG,
                symbol=symbol, timeframe=b.tf.value, direction=d, formed_at=b.ts[a],
                detected_at=b.close_time(c), bar_range=(b.ts[a], b.ts[c]),
                levels={"top": top, "bottom": bottom, "midpoint": (top + bottom) / 2},
                status=Status.CONFIRMED,
                invalidation=f"A close {'below' if up else 'above'} "
                             f"{b.fmt(bottom if up else top)}",
                invalidation_level=bottom if up else top,
                explanation=(f"{'Low' if up else 'High'} of {b.ts[c]:%Y-%m-%d %H:%M} "
                             f"({b.fmt(top if up else bottom)}) does not overlap the "
                             f"{'high' if up else 'low'} of {b.ts[a]:%Y-%m-%d %H:%M} "
                             f"({b.fmt(bottom if up else top)}): gap {b.fmt(top - bottom)} "
                             f"= {size / a_c:.2f} ATR."),
                params={"min_gap_atr": k_min, "atr_period": params["atr_period"]})
            for k in range(c + 1, len(b)):
                into = b.low[k] <= top if up else b.high[k] >= bottom
                if det.status is Status.CONFIRMED and into:
                    det.set_status(Status.MITIGATED, b.close_time(k),
                                   b.low[k] if up else b.high[k], "price traded into the gap")
                if (b.close[k] < bottom) if up else (b.close[k] > top):
                    det.set_status(Status.INVALIDATED, b.close_time(k), b.close[k],
                                   "closed beyond the far side of the gap")
                    break
            out.append(det)
    return out


def equal_levels(b: Bars, swings: list[Swing], atr: Atr, symbol: str, params: dict
                 ) -> list[Detection]:
    out = []
    tol_k = params["eq_tol_atr"]
    for high in (True, False):
        pts = [s for s in swings if s.high is high]
        for n, s2 in enumerate(pts):
            a = atr[s2.idx]
            if a is None:
                continue
            for s1 in reversed(pts[max(0, n - 5):n]):
                if abs(float(s1.price - s2.price)) > tol_k * a:
                    continue
                pool = max(s1.price, s2.price) if high else min(s1.price, s2.price)
                between = range(s1.idx + 1, s2.idx)
                if any((b.high[j] > pool) if high else (b.low[j] < pool) for j in between):
                    continue
                kind = Kind.EQUAL_HIGHS if high else Kind.EQUAL_LOWS
                det = Detection(
                    id=make_id(kind, symbol, b.tf.value, b.ts[s1.idx], Direction.NEUTRAL,
                               extra=f"{b.ts[s2.idx]:%Y%m%d%H%M}"),
                    kind=kind, symbol=symbol, timeframe=b.tf.value, direction=Direction.NEUTRAL,
                    formed_at=b.ts[s1.idx], detected_at=b.close_time(s2.confirm_idx),
                    bar_range=(b.ts[s1.idx], b.ts[s2.idx]),
                    levels={"first": s1.price, "second": s2.price, "pool": pool},
                    status=Status.CONFIRMED,
                    invalidation=f"Price trading {'above' if high else 'below'} {b.fmt(pool)} "
                                 "(the resting liquidity is taken)",
                    invalidation_level=pool,
                    explanation=(f"Swing {'highs' if high else 'lows'} {b.fmt(s1.price)} "
                                 f"({b.ts[s1.idx]:%Y-%m-%d %H:%M}) and {b.fmt(s2.price)} "
                                 f"({b.ts[s2.idx]:%Y-%m-%d %H:%M}) differ by "
                                 f"{abs(float(s1.price - s2.price)) / a:.2f} ATR; "
                                 f"{'buy' if high else 'sell'}-side liquidity likely rests "
                                 f"{'above' if high else 'below'}."),
                    params={"tolerance_atr": tol_k})
                for k in range(s2.confirm_idx + 1, len(b)):
                    if (b.high[k] > pool) if high else (b.low[k] < pool):
                        det.set_status(Status.MITIGATED, b.close_time(k),
                                       b.high[k] if high else b.low[k], "liquidity taken")
                        break
                out.append(det)
                break  # one pairing per swing
    return out


def support_resistance(b: Bars, swings: list[Swing], atr: Atr, symbol: str, params: dict
                       ) -> list[Detection]:
    vals = [a for a in atr if a is not None]
    if not vals or not swings or not len(b):
        return []
    tol = params["sr_tol_atr"] * statistics.median(vals)
    clusters: list[list[Swing]] = []
    for s in sorted(swings, key=lambda s: s.price):
        if clusters and abs(float(s.price) - _mean(clusters[-1])) <= tol:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    last_close = b.close[-1]
    out = []
    for cl in clusters:
        if len(cl) < params["sr_min_touches"]:
            continue
        chron = sorted(cl, key=lambda s: s.confirm_idx)
        confirm = chron[params["sr_min_touches"] - 1]
        level = sum((s.price for s in cl), Decimal(0)) / len(cl)
        level = level.quantize(min((s.price for s in cl), key=lambda p: p.as_tuple().exponent))
        role = "support" if level < last_close else "resistance"
        edge = min(s.price for s in cl) if role == "support" else max(s.price for s in cl)
        det = Detection(
            id=make_id(Kind.SUPPORT_RESISTANCE, symbol, b.tf.value, b.ts[chron[0].idx],
                       Direction.NEUTRAL, extra=b.fmt(level)),
            kind=Kind.SUPPORT_RESISTANCE, symbol=symbol, timeframe=b.tf.value,
            direction=Direction.NEUTRAL, formed_at=b.ts[chron[0].idx],
            detected_at=b.close_time(confirm.confirm_idx),
            bar_range=(b.ts[chron[0].idx], b.ts[chron[-1].idx]),
            levels={"level": level, "zone_top": max(s.price for s in cl),
                    "zone_bottom": min(s.price for s in cl), "touches": Decimal(len(cl))},
            status=Status.CONFIRMED,
            invalidation=(f"A close {'below' if role == 'support' else 'above'} the zone "
                          f"{b.fmt(edge)}"
                          " turns it into the opposite role"),
            invalidation_level=edge,
            explanation=(f"{len(cl)} swing points between {chron[0].price} and "
                         f"{chron[-1].price} cluster within {tol:.6g} (={params['sr_tol_atr']} x "
                         f"median ATR); currently {role} relative to the last close "
                         f"{b.fmt(last_close)}."),
            params={"tolerance_atr": params["sr_tol_atr"], "min_touches": params["sr_min_touches"]})
        out.append(det)
    out.sort(key=lambda d: (-int(d.levels["touches"]), -d.detected_at.timestamp()))
    return out[: params["sr_max_levels"]]


def _mean(cl: list[Swing]) -> float:
    return sum(float(s.price) for s in cl) / len(cl)


def fibonacci(b: Bars, swings: list[Swing], atr: Atr, symbol: str, params: dict
              ) -> list[Detection]:
    """Retracement of the most recent qualifying swing leg (latest swing + prior opposite)."""
    ordered = sorted(swings, key=lambda s: s.idx)
    for n in range(len(ordered) - 1, 0, -1):
        end = ordered[n]
        start = next((s for s in reversed(ordered[:n]) if s.high is not end.high), None)
        a = atr[end.idx]
        if start is None or a is None:
            continue
        leg = end.price - start.price
        if abs(float(leg)) < params["fib_min_atr"] * a:
            continue
        up = leg > 0
        d = Direction.BULLISH if up else Direction.BEARISH
        levels = {f"{r}": end.price - r * leg for r in FIB_RATIOS}
        det = Detection(
            id=make_id(Kind.FIBONACCI, symbol, b.tf.value, b.ts[start.idx], d,
                       extra=f"{b.ts[end.idx]:%Y%m%d%H%M}"),
            kind=Kind.FIBONACCI, symbol=symbol, timeframe=b.tf.value, direction=d,
            formed_at=b.ts[start.idx], detected_at=b.close_time(end.confirm_idx),
            bar_range=(b.ts[start.idx], b.ts[end.idx]), levels=levels, status=Status.CONFIRMED,
            invalidation=f"A close {'below' if up else 'above'} the leg origin "
                         f"{b.fmt(start.price)}",
            invalidation_level=start.price,
            explanation=(f"Retracement levels of the {'up' if up else 'down'} leg from "
                         f"{b.fmt(start.price)} ({b.ts[start.idx]:%Y-%m-%d %H:%M}) to "
                         f"{b.fmt(end.price)} ({b.ts[end.idx]:%Y-%m-%d %H:%M}), "
                         f"{abs(float(leg)) / a:.1f} ATR long. Ratio 0 = leg end, 1 = origin."),
            params={"min_leg_atr": params["fib_min_atr"], "ratios": [str(r) for r in FIB_RATIOS]})
        for k in range(end.confirm_idx + 1, len(b)):
            if (b.close[k] < start.price) if up else (b.close[k] > start.price):
                det.set_status(Status.INVALIDATED, b.close_time(k), b.close[k],
                               "closed beyond the leg origin")
                break
        return [det]
    return []


def volume_spikes(b: Bars, rvol: list[float | None], symbol: str, params: dict) -> list[Detection]:
    out = []
    for i, r in enumerate(rvol):
        if r is None or r < params["vol_spike_rvol"]:
            continue
        up = b.close[i] >= b.open[i]
        d = Direction.BULLISH if up else Direction.BEARISH
        out.append(Detection(
            id=make_id(Kind.VOLUME_SPIKE, symbol, b.tf.value, b.ts[i], d),
            kind=Kind.VOLUME_SPIKE, symbol=symbol, timeframe=b.tf.value, direction=d,
            formed_at=b.ts[i], detected_at=b.close_time(i), bar_range=(b.ts[i], b.ts[i]),
            levels={"high": b.high[i], "low": b.low[i], "volume": b.volume[i] or Decimal(0),
                    "relative_volume": Decimal(f"{r:.2f}")},
            status=Status.CONFIRMED,
            invalidation="Not applicable: a volume spike is an observation, not a level",
            explanation=(f"Volume {b.volume[i]} was {r:.2f}x the mean of the previous "
                         f"{params['vol_lookback']} bars, on a "
                         f"{'up' if up else 'down'}-close bar."),
            params={"min_relative_volume": params["vol_spike_rvol"],
                    "lookback": params["vol_lookback"]}))
    return out
