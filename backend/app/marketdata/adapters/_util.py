from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from app.marketdata.http import ProviderError


def dec(provider: str, value: object) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ProviderError(provider, f"unparseable number {value!r}") from exc


def utc_from_epoch(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=UTC)


def parse_rfc3339(provider: str, value: str) -> datetime:
    """Parse RFC 3339 timestamps with up to nanosecond precision."""
    try:
        v = value.replace("Z", "+00:00")
        if "." in v:  # trim fractional seconds beyond microseconds
            head, frac = v.split(".", 1)
            digits = "".join(ch for ch in frac if ch.isdigit())
            tz = frac[len(digits):]
            v = f"{head}.{digits[:6].ljust(6, '0')}{tz}"
        dt = datetime.fromisoformat(v)
    except ValueError as exc:
        raise ProviderError(provider, f"bad timestamp {value!r}") from exc
    return dt.astimezone(UTC)


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
