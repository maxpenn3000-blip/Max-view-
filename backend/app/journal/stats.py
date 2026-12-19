"""Performance statistics over closed paper trades (pure).

Values that cannot be computed (e.g. profit factor with no losing trade) are None, never a
made-up number.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal


def q(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class ClosedTrade:
    pnl: Decimal  # net of fees, USD
    r_multiple: Decimal | None  # pnl / initial risk; None without an initial stop
    closed_at: datetime


@dataclass(frozen=True)
class Stats:
    trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate: Decimal | None
    net_pnl: Decimal
    gross_profit: Decimal
    gross_loss: Decimal
    avg_win: Decimal | None
    avg_loss: Decimal | None
    expectancy: Decimal | None  # average net P&L per trade
    profit_factor: Decimal | None
    avg_r: Decimal | None
    r_trades: int
    largest_win: Decimal | None
    largest_loss: Decimal | None
    max_drawdown: Decimal  # USD, peak-to-trough on the equity points given
    max_drawdown_pct: Decimal | None
    longest_losing_streak: int


def _avg(xs: Sequence[Decimal]) -> Decimal | None:
    return q(sum(xs, Decimal(0)) / len(xs)) if xs else None


def max_drawdown(equity: Sequence[Decimal]) -> tuple[Decimal, Decimal | None]:
    peak: Decimal | None = None
    worst = Decimal(0)
    worst_pct: Decimal | None = None
    for e in equity:
        if peak is None or e > peak:
            peak = e
        dd = peak - e
        if dd > worst:
            worst = dd
            worst_pct = q(dd / peak * 100) if peak > 0 else None
    return q(worst), worst_pct


def compute(trades: Sequence[ClosedTrade], equity: Sequence[Decimal]) -> Stats:
    ordered = sorted(trades, key=lambda t: t.closed_at)
    wins = [t.pnl for t in ordered if t.pnl > 0]
    losses = [t.pnl for t in ordered if t.pnl < 0]
    gp, gl = sum(wins, Decimal(0)), -sum(losses, Decimal(0))
    rs = [t.r_multiple for t in ordered if t.r_multiple is not None]
    streak = longest = 0
    for t in ordered:
        streak = streak + 1 if t.pnl < 0 else 0
        longest = max(longest, streak)
    dd, dd_pct = max_drawdown(equity)
    n = len(ordered)
    return Stats(
        trades=n, wins=len(wins), losses=len(losses), breakeven=n - len(wins) - len(losses),
        win_rate=q(Decimal(len(wins)) / n * 100) if n else None,
        net_pnl=q(gp - gl), gross_profit=q(gp), gross_loss=q(gl),
        avg_win=_avg(wins), avg_loss=_avg(losses),
        expectancy=_avg([t.pnl for t in ordered]),
        profit_factor=q(gp / gl) if gl > 0 else None,
        avg_r=_avg(rs), r_trades=len(rs),
        largest_win=max(wins) if wins else None, largest_loss=min(losses) if losses else None,
        max_drawdown=dd, max_drawdown_pct=dd_pct, longest_losing_streak=longest,
    )
