"""Trading-session boundaries (pure). Daily loss and lockouts are measured per session.

The default reset, 17:00 America/New_York, is the conventional FX/futures day boundary.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo


def parse_hhmm(s: str) -> time:
    hh, mm = s.split(":")
    t = time(int(hh), int(mm))
    return t


def session_bounds(now: datetime, reset: str, tz: str) -> tuple[datetime, datetime]:
    """(start, end) in UTC of the session containing ``now``: start <= now < end."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    zone = ZoneInfo(tz)
    at = parse_hhmm(reset)
    local = now.astimezone(zone)

    def boundary(day_offset: int) -> datetime:
        d = (local + timedelta(days=day_offset)).date()
        # fold=0 and zoneinfo resolve DST gaps/overlaps deterministically
        return datetime.combine(d, at, tzinfo=zone).astimezone(UTC)

    today = boundary(0)
    if now >= today:
        return today, boundary(1)
    return boundary(-1), today
