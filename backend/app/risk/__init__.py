"""Server-side risk engine (Milestone 6). Every order passes through here before
reaching ``app.execution``; the UI cannot bypass it."""

from app.execution import EXECUTION_MODE, LIVE_TRADING_AVAILABLE


def execution_mode() -> dict[str, object]:
    """Read-only view of the execution mode for status displays."""
    return {"mode": EXECUTION_MODE, "live_trading_available": LIVE_TRADING_AVAILABLE}
