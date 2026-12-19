"""Swing points, market structure (BOS / CHoCH), order blocks and liquidity sweeps.

All rules are evaluated bar by bar in time order, using only information available at
the close of the bar being processed (no look-ahead):

* **Swing high** at bar i: high[i] is strictly greater than the ``left`` previous highs and
  greater than or equal to the ``right`` following highs. It is *known* only at the close
  of bar i+right, so that is its detection time.
* **Break of structure (BOS)**: a close beyond the most recent confirmed, unbroken swing
  level in the direction of the current structure (or when no structure is set yet).
* **Change of character (CHoCH)**: the same break, but against the current structure.
* **Order block**: the last opposite-coloured candle before the move that produced a
  BOS/CHoCH (searched back to the protective swing). Zone = that candle's high..low.
* **Liquidity sweep**: a bar trades beyond a confirmed swing level but closes back on the
  original side, without a close beyond it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.ta.model import Detection, Direction, Kind, Status, make_id
from app.ta.series import Bars


@dataclass
class Swing:
    idx: int
    high: bool  # True = swing high, False = swing low
    price: Decimal
    confirm_idx: int
    broken: bool = False
    swept: bool = False
    meta: dict = field(default_factory=dict)


def find_swings(b: Bars, left: int = 3, right: int = 3) -> list[Swing]:
    out: list[Swing] = []
    for i in range(left, len(b) - right):
        h, lo = b.high[i], b.low[i]
        if all(h > b.high[j] for j in range(i - left, i)) and all(
                h >= b.high[j] for j in range(i + 1, i + right + 1)):
            out.append(Swing(i, True, h, i + right))
        if all(lo < b.low[j] for j in range(i - left, i)) and all(
                lo <= b.low[j] for j in range(i + 1, i + right + 1)):
            out.append(Swing(i, False, lo, i + right))
    return sorted(out, key=lambda s: (s.confirm_idx, s.idx))


def swing_detections(b: Bars, swings: list[Swing], symbol: str, params: dict) -> list[Detection]:
    out = []
    for s in swings:
        kind = Kind.SWING_HIGH if s.high else Kind.SWING_LOW
        d = Direction.BEARISH if s.high else Direction.BULLISH
        side = "above" if s.high else "below"
        det = Detection(
            id=make_id(kind, symbol, b.tf.value, b.ts[s.idx], d), kind=kind, symbol=symbol,
            timeframe=b.tf.value, direction=d, formed_at=b.ts[s.idx],
            detected_at=b.close_time(s.confirm_idx), bar_range=(b.ts[s.idx - params["left"]],
                                                                b.ts[s.confirm_idx]),
            levels={"price": s.price}, status=Status.CONFIRMED,
            invalidation=f"A close {side} {b.fmt(s.price)}",
            invalidation_level=s.price,
            explanation=(f"Bar {b.ts[s.idx]:%Y-%m-%d %H:%M} {'high' if s.high else 'low'} "
                         f"{b.fmt(s.price)} is the {'highest' if s.high else 'lowest'} of "
                         f"{params['left']} bars before and {params['right']} bars after."),
            params={"left": params["left"], "right": params["right"]})
        for k in range(s.confirm_idx + 1, len(b)):
            if (b.close[k] > s.price) if s.high else (b.close[k] < s.price):
                det.set_status(Status.INVALIDATED, b.close_time(k), b.close[k],
                               f"closed {side} the swing level")
                break
        out.append(det)
    return out


def structure(b: Bars, swings: list[Swing], symbol: str, params: dict) -> list[Detection]:
    """BOS, CHoCH, order blocks and liquidity sweeps in one chronological pass."""
    out: list[Detection] = []
    by_confirm: dict[int, list[Swing]] = {}
    for s in swings:
        by_confirm.setdefault(s.confirm_idx, []).append(s)
    level_high: Swing | None = None  # most recent confirmed swing high, unbroken
    level_low: Swing | None = None
    last_high: Swing | None = None  # most recent confirmed swing high, broken or not
    last_low: Swing | None = None
    trend: Direction | None = None
    ob_ids: set[str] = set()  # an order block is its candle: two breaks can pick the same one

    for i in range(len(b)):
        c = b.close[i]
        for lvl, up in ((level_high, True), (level_low, False)):
            if lvl is None or lvl.broken:
                continue
            beyond = c > lvl.price if up else c < lvl.price
            wick = b.high[i] > lvl.price if up else b.low[i] < lvl.price
            if beyond:
                lvl.broken = True
                direction = Direction.BULLISH if up else Direction.BEARISH
                against = trend is not None and trend is not direction
                kind = Kind.CHOCH if against else Kind.BOS
                protective = last_low if up else last_high
                out.append(_break(b, i, lvl, kind, direction, protective, trend, symbol, params))
                ob = _order_block(b, i, lvl, direction, protective, symbol, kind, params)
                if ob and ob.id not in ob_ids:
                    ob_ids.add(ob.id)
                    out.append(ob)
                trend = direction
            elif wick and not lvl.swept:
                lvl.swept = True
                out.append(_sweep(b, i, lvl, symbol, params))
        # Swings confirmed at this bar's close become usable from the next bar.
        for s in by_confirm.get(i, []):
            if s.high:
                level_high, last_high = s, s
            else:
                level_low, last_low = s, s
    return out


def _break(b: Bars, i: int, lvl: Swing, kind: Kind, d: Direction, protective: Swing | None,
           prior: Direction | None, symbol: str, params: dict) -> Detection:
    up = d is Direction.BULLISH
    word = "above" if up else "below"
    ctx = ("no prior structure in the analysed window" if prior is None
           else f"prior structure was {prior.value}")
    det = Detection(
        id=make_id(kind, symbol, b.tf.value, b.ts[lvl.idx], d), kind=kind, symbol=symbol,
        timeframe=b.tf.value, direction=d, formed_at=b.ts[lvl.idx],
        detected_at=b.close_time(i), bar_range=(b.ts[lvl.idx], b.ts[i]),
        levels={"broken_level": lvl.price, "break_close": b.close[i],
                **({"protective_swing": protective.price} if protective else {})},
        status=Status.CONFIRMED,
        invalidation=(f"A close {'below' if up else 'above'} the protective swing "
                      f"{b.fmt(protective.price)}" if protective
                      else "No protective swing in the analysed window"),
        invalidation_level=protective.price if protective else None,
        explanation=(f"Bar {b.ts[i]:%Y-%m-%d %H:%M} closed at {b.fmt(b.close[i])}, {word} the "
                     f"swing {'high' if up else 'low'} {b.fmt(lvl.price)} from "
                     f"{b.ts[lvl.idx]:%Y-%m-%d %H:%M}; {ctx}."),
        params={"left": params["left"], "right": params["right"], "rule": "close beyond swing"})
    if protective:
        for k in range(i + 1, len(b)):
            if (b.close[k] < protective.price) if up else (b.close[k] > protective.price):
                det.set_status(Status.INVALIDATED, b.close_time(k), b.close[k],
                               "closed beyond the protective swing")
                break
    return det


def _order_block(b: Bars, i: int, lvl: Swing, d: Direction, protective: Swing | None,
                 symbol: str, cause: Kind, params: dict) -> Detection | None:
    up = d is Direction.BULLISH
    stop = protective.idx if protective else max(0, i - params["ob_lookback"])
    j = next((k for k in range(i, stop - 1, -1)
              if (b.close[k] < b.open[k] if up else b.close[k] > b.open[k])), None)
    if j is None:
        return None
    top, bottom = b.high[j], b.low[j]
    det = Detection(
        id=make_id(Kind.ORDER_BLOCK, symbol, b.tf.value, b.ts[j], d), kind=Kind.ORDER_BLOCK,
        symbol=symbol, timeframe=b.tf.value, direction=d, formed_at=b.ts[j],
        detected_at=b.close_time(i), bar_range=(b.ts[j], b.ts[i]),
        levels={"top": top, "bottom": bottom}, status=Status.CONFIRMED,
        invalidation=f"A close {'below' if up else 'above'} {b.fmt(bottom if up else top)}",
        invalidation_level=bottom if up else top,
        explanation=(f"Last {'down' if up else 'up'}-close candle ({b.ts[j]:%Y-%m-%d %H:%M}) "
                     f"before the move that produced the {cause.value.replace('_', ' ')} at "
                     f"{b.ts[i]:%Y-%m-%d %H:%M}. Zone = that candle's high..low."),
        params={"lookback_bars": params["ob_lookback"], "zone": "candle high-low"})
    for k in range(i + 1, len(b)):
        if det.status is Status.CONFIRMED and (b.low[k] <= top if up else b.high[k] >= bottom):
            det.set_status(Status.MITIGATED, b.close_time(k), b.low[k] if up else b.high[k],
                           "price returned into the zone")
        if (b.close[k] < bottom) if up else (b.close[k] > top):
            det.set_status(Status.INVALIDATED, b.close_time(k), b.close[k],
                           "closed through the zone")
            break
    return det


def _sweep(b: Bars, i: int, lvl: Swing, symbol: str, params: dict) -> Detection:
    up = lvl.high  # swept a high = buy-side liquidity taken, bearish implication
    d = Direction.BEARISH if up else Direction.BULLISH
    extreme = b.high[i] if up else b.low[i]
    det = Detection(
        id=make_id(Kind.LIQUIDITY_SWEEP, symbol, b.tf.value, b.ts[i], d, extra=b.fmt(lvl.price)),
        kind=Kind.LIQUIDITY_SWEEP, symbol=symbol, timeframe=b.tf.value, direction=d,
        formed_at=b.ts[i], detected_at=b.close_time(i), bar_range=(b.ts[lvl.idx], b.ts[i]),
        levels={"swept_level": lvl.price, "sweep_extreme": extreme, "close": b.close[i]},
        status=Status.CONFIRMED,
        invalidation=f"A close {'above' if up else 'below'} the sweep extreme {b.fmt(extreme)}",
        invalidation_level=extreme,
        explanation=(f"Bar {b.ts[i]:%Y-%m-%d %H:%M} traded to {b.fmt(extreme)}, beyond the swing "
                     f"{'high' if up else 'low'} {b.fmt(lvl.price)}, but closed back at "
                     f"{b.fmt(b.close[i])}."),
        params={"left": params["left"], "right": params["right"],
                "rule": "wick beyond, close inside"})
    for k in range(i + 1, len(b)):
        if (b.close[k] > extreme) if up else (b.close[k] < extreme):
            det.set_status(Status.INVALIDATED, b.close_time(k), b.close[k],
                           "closed beyond the sweep extreme")
            break
    return det
