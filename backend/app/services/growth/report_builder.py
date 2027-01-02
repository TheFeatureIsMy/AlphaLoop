"""Report builder — generates GrowthReport from trade metrics."""
from __future__ import annotations

from app.schemas.growth import TradeMetrics, Finding


def generate_findings(metrics: TradeMetrics) -> list[Finding]:
    findings: list[Finding] = []

    if metrics.total_trades == 0:
        findings.append(Finding(
            category="pattern",
            description="No trades in the review period",
        ))
        return findings

    if metrics.win_rate >= 0.6:
        findings.append(Finding(
            category="strength",
            description=f"Strong win rate at {metrics.win_rate:.1%}",
            evidence={"win_rate": metrics.win_rate, "total_trades": metrics.total_trades},
        ))
    elif metrics.win_rate < 0.4 and metrics.total_trades >= 5:
        findings.append(Finding(
            category="weakness",
            description=f"Low win rate at {metrics.win_rate:.1%}",
            evidence={"win_rate": metrics.win_rate, "total_trades": metrics.total_trades},
        ))

    # `profit_factor is None` means no losing trade, so the ratio is undefined.
    # 0.0 is also treated as undefined: it is unreachable from the currency-based
    # computation, and persisted reports written before this field became optional
    # used 0.0 as the same sentinel.
    pf = metrics.profit_factor
    if pf is not None and pf > 0:
        if pf >= 2.0:
            findings.append(Finding(
                category="strength",
                description=f"Excellent profit factor of {pf:.2f}",
                evidence={"profit_factor": pf},
            ))
        elif pf < 1.0:
            findings.append(Finding(
                category="risk",
                description=f"Profit factor below 1.0 ({pf:.2f}) — net losing strategy",
                evidence={"profit_factor": pf},
            ))
    elif metrics.loss_count == 0:
        findings.append(Finding(
            category="strength",
            description="No losing trade in the review period — profit factor is undefined",
            evidence={"win_count": metrics.win_count, "loss_count": 0},
        ))

    if metrics.max_drawdown_pct > 10.0:
        findings.append(Finding(
            category="risk",
            description=f"Largest single-trade loss at {metrics.max_drawdown_pct:.1f}%",
            evidence={"max_drawdown_pct": metrics.max_drawdown_pct},
        ))

    if metrics.avg_hold_duration_hours > 0 and metrics.avg_hold_duration_hours < 0.5:
        findings.append(Finding(
            category="pattern",
            description=f"Very short average hold time ({metrics.avg_hold_duration_hours:.1f}h) — possible scalping",
            evidence={"avg_hold_duration_hours": metrics.avg_hold_duration_hours},
        ))

    return findings


def generate_suggestions(metrics: TradeMetrics, findings: list[Finding]) -> list[str]:
    suggestions: list[str] = []

    risk_findings = [f for f in findings if f.category == "risk"]
    weakness_findings = [f for f in findings if f.category == "weakness"]

    if any(
        "drawdown" in f.description.lower() or "max_drawdown_pct" in (f.evidence or {})
        for f in risk_findings
    ):
        suggestions.append("Consider tightening stop-loss or reducing position size to limit single-trade loss")

    if any(f for f in weakness_findings if "win rate" in f.description.lower()):
        suggestions.append("Review entry conditions — low win rate may indicate weak signal quality")

    if metrics.profit_factor is not None and 0 < metrics.profit_factor < 1.0:
        suggestions.append("Net losing strategy — consider pausing and reviewing entry/exit logic")

    if metrics.avg_loss_pct != 0 and metrics.avg_profit_pct != 0:
        rr = abs(metrics.avg_profit_pct / metrics.avg_loss_pct) if metrics.avg_loss_pct != 0 else 0
        if rr < 1.0 and rr > 0:
            suggestions.append(f"Risk/reward ratio is {rr:.2f} — consider widening take-profit or tightening stop-loss")

    return suggestions
