"""Trade analyzer — computes TradeMetrics from ExecutionTrade rows."""
from __future__ import annotations

from app.domain.order import ExecutionTrade
from app.schemas.growth import TradeMetrics


def compute_metrics(trades: list[ExecutionTrade]) -> TradeMetrics:
    if not trades:
        return TradeMetrics(pct_unit="percentage_points")

    wins, losses, breakevens = 0, 0, 0
    total_pnl = 0.0
    gross_profit = 0.0
    gross_loss = 0.0
    profits: list[float] = []
    loss_amts: list[float] = []
    best = float("-inf")
    worst = float("inf")
    hold_hours: list[float] = []
    symbols: set[str] = set()

    for t in trades:
        # `profit_pct` is a ratio on both input paths (ExecutionTrade stores
        # freqtrade's `profit_ratio` verbatim, and the paper projection divides
        # PaperSignalPosition.pnl_pct by 100). TradeMetrics.*_pct are percentage
        # points, so convert once here rather than in every consumer.
        pct = float(t.profit_pct or 0) * 100.0
        pnl = float(t.profit_abs or 0)
        total_pnl += pnl

        if pct > 0:
            wins += 1
            profits.append(pct)
            gross_profit += pnl
        elif pct < 0:
            losses += 1
            loss_amts.append(pct)
            gross_loss -= pnl
        else:
            breakevens += 1

        best = max(best, pct)
        worst = min(worst, pct)
        symbols.add(t.symbol)

        if t.opened_at and t.closed_at:
            delta = (t.closed_at - t.opened_at).total_seconds() / 3600
            hold_hours.append(delta)

    n = len(trades)
    total_profit = sum(profits) if profits else 0.0

    return TradeMetrics(
        total_trades=n,
        win_count=wins,
        loss_count=losses,
        breakeven_count=breakevens,
        win_rate=round(wins / n, 4) if n else 0.0,
        total_pnl=round(total_pnl, 6),
        avg_profit_pct=round(total_profit / len(profits), 4) if profits else 0.0,
        avg_loss_pct=round(sum(loss_amts) / len(loss_amts), 4) if loss_amts else 0.0,
        # `max_drawdown_pct` is the largest single-trade loss, not an equity-curve
        # drawdown: no starting equity reaches this function, so a true percentage
        # drawdown is undefined here. The field name is kept for persisted reports.
        max_drawdown_pct=round(abs(worst), 4) if worst < 0 else 0.0,
        best_trade_pct=round(best, 4) if best != float("-inf") else 0.0,
        worst_trade_pct=round(worst, 4) if worst != float("inf") else 0.0,
        avg_hold_duration_hours=round(sum(hold_hours) / len(hold_hours), 2) if hold_hours else 0.0,
        # Gross profit over gross loss in currency. Dividing summed percentages
        # instead weights a 0.5% win on $100 the same as a 0.5% win on $10,000.
        # No losing trade → undefined, not 0.0 (which reads as "no profit").
        profit_factor=round(gross_profit / gross_loss, 4) if gross_loss > 0 else None,
        symbols_traded=sorted(symbols),
        pct_unit="percentage_points",
    )
