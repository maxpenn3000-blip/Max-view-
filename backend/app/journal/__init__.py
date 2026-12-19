"""Trade journal: notes, tags, setups and screenshots for paper trades, plus statistics."""

from __future__ import annotations

from decimal import Decimal

from app.journal.stats import ClosedTrade, q
from app.persistence.models import PaperPosition


def net_pnl(p: PaperPosition) -> Decimal:
    return q(p.realized_pnl - p.fees)


def r_multiple(p: PaperPosition) -> Decimal | None:
    if p.initial_risk is None or p.initial_risk <= 0:
        return None
    return q(net_pnl(p) / p.initial_risk)


def avg_exit(p: PaperPosition) -> Decimal | None:
    closed = p.initial_qty - p.qty
    return q(p.exit_value / closed) if closed > 0 else None


def closed_trade(p: PaperPosition) -> ClosedTrade:
    assert p.closed_at is not None  # noqa: S101
    return ClosedTrade(net_pnl(p), r_multiple(p), p.closed_at)
