"""Opening-range breakout, session-aware per asset class.

The opening range is the high/low of the first ``orb_minutes`` after the session open.
A breakout is the first *close* beyond it before the next session opens. It is
*invalidated* by a later close back inside the range during the same session.

A session whose opening range is incomplete (missing bars) is skipped: the range would
be wrong, and bars are never filled in.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.ta.model import Detection, Direction, Kind, Status, make_id
from app.ta.series import Bars

# (time zone, hour, minute) of the session open used for the opening range.
SESSIONS: dict[str, tuple[str, int, int, str]] = {
    "stock": ("America/New_York", 9, 30, "US cash open 09:30 New York"),
    "etf": ("America/New_York", 9, 30, "US cash open 09:30 New York"),
    "index": ("America/New_York", 9, 30, "US cash open 09:30 New York"),
    "future": ("America/New_York", 9, 30, "US cash open 09:30 New York"),
    "commodity": ("America/New_York", 9, 30, "US cash open 09:30 New York"),
    "forex": ("Europe/London", 8, 0, "London open 08:00 London"),
    "crypto": ("UTC", 0, 0, "UTC day open 00:00"),
}


def session_opens(start: datetime, end: datetime, asset_class: str) -> list[datetime]:
    tz_name, hh, mm, _ = SESSIONS[asset_class]
    tz = ZoneInfo(tz_name)
    day = start.astimezone(tz).date() - timedelta(days=1)
    last = end.astimezone(tz).date()
    out = []
    while day <= last:
        out.append(datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).astimezone(UTC))
        day += timedelta(days=1)
    return out


def opening_range_breakouts(b: Bars, asset_class: str, symbol: str, params: dict
                            ) -> list[Detection]:
    minutes = params["orb_minutes"]
    rng = timedelta(minutes=minutes)
    if not len(b) or asset_class not in SESSIONS or b.step > rng or rng % b.step:
        return []
    need = rng // b.step
    index = {t: i for i, t in enumerate(b.ts)}
    out = []
    opens = session_opens(b.ts[0], b.ts[-1], asset_class)
    for n, o in enumerate(opens):
        idx = [index.get(o + k * b.step) for k in range(need)]
        if any(i is None for i in idx):
            continue  # incomplete opening range: not evaluated
        r_hi = max(b.high[i] for i in idx)  # type: ignore[index]
        r_lo = min(b.low[i] for i in idx)  # type: ignore[index]
        session_end = opens[n + 1] if n + 1 < len(opens) else o + timedelta(days=1)
        first = idx[-1] + 1  # type: ignore[operator]
        k = first
        while k < len(b) and b.ts[k] < session_end:
            up = b.close[k] > r_hi
            if up or b.close[k] < r_lo:
                d = Direction.BULLISH if up else Direction.BEARISH
                edge = r_hi if up else r_lo
                det = Detection(
                    id=make_id(Kind.OPENING_RANGE_BREAKOUT, symbol, b.tf.value, o, d),
                    kind=Kind.OPENING_RANGE_BREAKOUT, symbol=symbol, timeframe=b.tf.value,
                    direction=d, formed_at=o, detected_at=b.close_time(k),
                    bar_range=(o, b.ts[k]),
                    levels={"range_high": r_hi, "range_low": r_lo, "breakout_close": b.close[k]},
                    status=Status.CONFIRMED,
                    invalidation=f"A close back {'below' if up else 'above'} {b.fmt(edge)} "
                                 "before the next session open",
                    invalidation_level=edge,
                    explanation=(f"Opening range {b.fmt(r_lo)}-{b.fmt(r_hi)} "
                                 f"({minutes} min from {SESSIONS[asset_class][3]}); bar "
                                 f"{b.ts[k]:%Y-%m-%d %H:%M} closed {'above' if up else 'below'} "
                                 f"it at {b.fmt(b.close[k])}."),
                    params={"range_minutes": minutes, "session": SESSIONS[asset_class][3]})
                for j in range(k + 1, len(b)):
                    if b.ts[j] >= session_end:
                        break
                    if (b.close[j] < r_hi) if up else (b.close[j] > r_lo):
                        det.set_status(Status.INVALIDATED, b.close_time(j), b.close[j],
                                       "closed back inside the opening range")
                        break
                out.append(det)
                break
            k += 1
    return out
