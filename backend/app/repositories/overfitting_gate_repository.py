"""Repository for persisted OverfittingGateEvaluation records & fail-closed clearance checks."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.domain.strategy import OverfittingGateEvaluation


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


@dataclass
class GateClearance:
    cleared: bool
    reason: str
    evaluation: OverfittingGateEvaluation | None = None


def extract_summary_metrics(report: dict[str, Any]) -> dict[str, Any]:
    """Build compact summary dict from a run_robustness_suite output."""
    wf = report.get("rolling_walk_forward") or {}
    mc = report.get("monte_carlo") or {}
    dsr = report.get("deflated_sharpe") or {}
    pbo = report.get("pbo") or {}
    return {
        "wfe": report.get("walk_forward_efficiency"),
        "wf_folds_evaluated": wf.get("folds_evaluated"),
        "wf_positive_fold_ratio": wf.get("oos_positive_fold_ratio"),
        "wf_mean_oos_sharpe": wf.get("mean_oos_sharpe"),
        "wf_mean_wfe": wf.get("mean_wfe"),
        "wf_total_oos_trades": wf.get("total_oos_trades"),
        "mc_prob_positive_pct": mc.get("prob_positive_pct"),
        "mc_max_drawdown_p95_pct": mc.get("max_drawdown_p95_pct"),
        "mc_return_p5_pct": mc.get("return_p5_pct"),
        "dsr": dsr.get("dsr"),
        "psr": dsr.get("psr"),
        "pbo": pbo.get("pbo"),
        "pbo_pct": pbo.get("pbo_pct"),
        "plateau_positive_pct": report.get("plateau_positive_pct"),
    }


class OverfittingGateRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def record_evaluation(
        self,
        *,
        report: dict[str, Any],
        strategy_id: uuid.UUID | None = None,
        strategy_version_id: uuid.UUID | None = None,
        tenant_id: int | None = None,
        store_full_report: bool = True,
    ) -> OverfittingGateEvaluation:
        gate = report.get("overfitting_gate") or {}
        dsr = report.get("deflated_sharpe") or {}
        now = _utcnow()
        row = OverfittingGateEvaluation(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            strategy_id=strategy_id,
            strategy_version_id=strategy_version_id,
            dsl_hash=str(gate.get("dsl_hash") or report.get("dsl_hash") or ""),
            passed=bool(gate.get("passed", False)),
            status=str(gate.get("status") or ("PASSED" if gate.get("passed") else "FAILED")),
            verdict=str(report.get("verdict") or "OVERFIT_RISK"),
            data_source_mode=str(report.get("data_source_mode") or "unknown"),
            timeframe=str(report.get("timeframe") or "1d"),
            n_trials=int(dsr.get("n_trials") or report.get("plateau_cells_evaluated") or 1),
            summary_metrics=extract_summary_metrics(report),
            blocking_reasons=list(gate.get("blocking_reasons") or []),
            report_payload=report if store_full_report else None,
            evaluated_at=now,
            created_at=now,
        )
        self._db.add(row)
        self._db.flush()
        return row

    def get_latest_evaluation(
        self,
        *,
        dsl_hash: str,
        strategy_version_id: uuid.UUID | None = None,
        tenant_id: int | None = None,
    ) -> OverfittingGateEvaluation | None:
        if not dsl_hash:
            return None
        stmt = select(OverfittingGateEvaluation).where(
            OverfittingGateEvaluation.dsl_hash == dsl_hash
        )
        if strategy_version_id is not None:
            stmt = stmt.where(
                or_(
                    OverfittingGateEvaluation.strategy_version_id == strategy_version_id,
                    OverfittingGateEvaluation.strategy_version_id.is_(None),
                )
            )
        if tenant_id is not None:
            stmt = stmt.where(
                or_(
                    OverfittingGateEvaluation.tenant_id == tenant_id,
                    OverfittingGateEvaluation.tenant_id.is_(None),
                )
            )
        stmt = stmt.order_by(
            desc(OverfittingGateEvaluation.evaluated_at),
            desc(OverfittingGateEvaluation.created_at),
        ).limit(1)
        return self._db.scalar(stmt)

    def check_gate_clearance(
        self,
        *,
        dsl_hash: str,
        strategy_version_id: uuid.UUID | None = None,
        tenant_id: int | None = None,
        max_age_days: int = 90,
        allow_offline_benchmark: bool = False,
    ) -> GateClearance:
        """Fail-closed check whether ``dsl_hash`` holds a valid passing gate."""
        if not dsl_hash:
            return GateClearance(cleared=False, reason="overfitting_gate_missing_dsl_hash")

        ev = self.get_latest_evaluation(
            dsl_hash=dsl_hash,
            strategy_version_id=strategy_version_id,
            tenant_id=tenant_id,
        )
        if ev is None:
            return GateClearance(cleared=False, reason="overfitting_gate_missing")

        if not ev.passed or ev.status != "PASSED":
            reasons = ",".join(str(r) for r in (ev.blocking_reasons or [])[:5])
            suffix = reasons or ev.status.lower()
            return GateClearance(
                cleared=False,
                reason=f"overfitting_gate_failed:{suffix}",
                evaluation=ev,
            )

        if ev.data_source_mode == "offline_benchmark" and not allow_offline_benchmark:
            return GateClearance(
                cleared=False,
                reason="overfitting_gate_offline_benchmark_only",
                evaluation=ev,
            )

        if max_age_days > 0:
            eval_time = _naive(ev.evaluated_at) or _naive(ev.created_at)
            if eval_time is None or (_utcnow() - eval_time) > timedelta(days=max_age_days):
                return GateClearance(
                    cleared=False,
                    reason="overfitting_gate_expired",
                    evaluation=ev,
                )

        return GateClearance(cleared=True, reason="overfitting_gate_passed", evaluation=ev)
