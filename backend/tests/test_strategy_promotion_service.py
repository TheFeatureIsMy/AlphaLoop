"""Tests for StrategyPromotionService."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from app.domain.enums import StrategyVersionStatus, StrategyRunMode
from app.domain.execution import StrategyRun
from app.domain.ledger import ExecutionLedgerEvent
from app.domain.strategy import OverfittingGateEvaluation, StrategyV2, StrategyVersion
from app.repositories.ledger_repository import LedgerRepository
from app.services.strategy_promotion_service import (
    StrategyPromotionService,
    PromotionCriteria,
    _utcnow,
)


def _make_strategy_and_run(
    session: Session,
    version_status: str = "paper_running",
    started_hours_ago: float = 100,
    source_type: str = "manual",
    seed_passing_gate: bool = True,
) -> tuple[StrategyVersion, StrategyRun]:
    strategy = StrategyV2(
        name="Test Strategy",
        strategy_type="rule_dsl",
        source_type=source_type,
        status="active",
    )
    session.add(strategy)
    session.flush()

    version = StrategyVersion(
        strategy_id=strategy.id,
        version_no=1,
        status=version_status,
        dsl_version="2.5",
        rule_dsl={"schema_version": "2.5"},
        dsl_hash="abc",
        created_by="test",
    )
    session.add(version)
    session.flush()

    if seed_passing_gate:
        session.add(OverfittingGateEvaluation(
            strategy_id=strategy.id,
            strategy_version_id=version.id,
            dsl_hash=version.dsl_hash,
            passed=True,
            status="PASSED",
            verdict="ROBUST",
            data_source_mode="exchange_live",
            timeframe="1d",
            n_trials=16,
            summary_metrics={"dsr": 0.85, "pbo": 0.2},
            blocking_reasons=[],
        ))
        session.flush()

    run = StrategyRun(
        strategy_version_id=version.id,
        mode=StrategyRunMode.DRY_RUN.value,
        status="running",
        started_at=_utcnow() - timedelta(hours=started_hours_ago),
    )
    session.add(run)
    session.flush()
    return version, run


def _add_closed_trades(session: Session, strategy_run_id: uuid.UUID, wins: int, losses: int):
    ledger = LedgerRepository(session)
    now = _utcnow()
    for i in range(wins):
        payload = {"profit_ratio": 0.05, "trade_id": f"win-{i}"}
        event_hash = LedgerRepository.compute_event_hash(
            "freqtrade", f"win-{strategy_run_id}-{i}", "FREQTRADE_TRADE_CLOSED", payload, now,
        )
        evt = ExecutionLedgerEvent(
            id=uuid.uuid4(), event_time=now,
            event_type="FREQTRADE_TRADE_CLOSED",
            source_system="freqtrade",
            source_event_id=f"win-{strategy_run_id}-{i}",
            event_hash=event_hash,
            strategy_run_id=strategy_run_id,
            normalized_payload=payload,
        )
        ledger.append(evt)
    for i in range(losses):
        payload = {"profit_ratio": -0.03, "trade_id": f"loss-{i}"}
        event_hash = LedgerRepository.compute_event_hash(
            "freqtrade", f"loss-{strategy_run_id}-{i}", "FREQTRADE_TRADE_CLOSED", payload, now,
        )
        evt = ExecutionLedgerEvent(
            id=uuid.uuid4(), event_time=now,
            event_type="FREQTRADE_TRADE_CLOSED",
            source_system="freqtrade",
            source_event_id=f"loss-{strategy_run_id}-{i}",
            event_hash=event_hash,
            strategy_run_id=strategy_run_id,
            normalized_payload=payload,
        )
        ledger.append(evt)


class TestStrategyPromotionService:
    def test_promotes_when_all_criteria_met(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100)
        _add_closed_trades(session, run.id, wins=4, losses=2)
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            min_dryrun_hours=72, min_total_trades=5, min_win_rate=0.4,
        ))
        promoted = svc.promote_if_eligible(run.id)
        session.commit()

        assert promoted is True
        refreshed = session.get(StrategyVersion, version.id)
        assert refreshed.status == StrategyVersionStatus.PAPER_PASSED.value

    def test_not_promoted_insufficient_duration(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=24)
        _add_closed_trades(session, run.id, wins=5, losses=1)
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(min_dryrun_hours=72))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert "duration" in result.reason

    def test_not_promoted_insufficient_trades(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100)
        _add_closed_trades(session, run.id, wins=2, losses=1)
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(min_total_trades=5))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert "insufficient_trades" in result.reason

    def test_not_promoted_low_win_rate(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100)
        _add_closed_trades(session, run.id, wins=1, losses=5)
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            min_total_trades=5, min_win_rate=0.4,
        ))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert "win_rate" in result.reason

    def test_not_promoted_wrong_status(self, session: Session):
        version, run = _make_strategy_and_run(session, version_status="draft", started_hours_ago=100)
        session.commit()

        svc = StrategyPromotionService(session)
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert "wrong_status" in result.reason

    def test_not_promoted_circuit_breaker(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100)
        _add_closed_trades(session, run.id, wins=5, losses=1)

        # Add circuit breaker event
        ledger = LedgerRepository(session)
        now = _utcnow()
        payload = {"reason": "daily_loss"}
        event_hash = LedgerRepository.compute_event_hash(
            "alphaloop", f"cb-{run.id}", "CIRCUIT_BREAKER_TRIPPED", payload, now,
        )
        evt = ExecutionLedgerEvent(
            id=uuid.uuid4(), event_time=now,
            event_type="CIRCUIT_BREAKER_TRIPPED",
            source_system="alphaloop",
            source_event_id=f"cb-{run.id}",
            event_hash=event_hash,
            strategy_run_id=run.id,
            normalized_payload=payload,
        )
        ledger.append(evt)
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            max_circuit_breaker_trips=0,
        ))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert "circuit_breaker" in result.reason

    def test_promotion_writes_ledger_event(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100)
        _add_closed_trades(session, run.id, wins=4, losses=2)
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            min_dryrun_hours=72, min_total_trades=5, min_win_rate=0.4,
        ))
        svc.promote_if_eligible(run.id)
        session.commit()

        from sqlalchemy import select
        events = list(session.scalars(
            select(ExecutionLedgerEvent).where(
                ExecutionLedgerEvent.event_type == "ALPHALOOP_STRATEGY_PROMOTED"
            )
        ).all())
        assert len(events) == 1
        assert events[0].normalized_payload["to_status"] == "paper_passed"
        assert events[0].normalized_payload["overfitting_gate_evaluation_id"] is not None

    @pytest.mark.parametrize("source_type", ["manual", "research", "copilot", "shadow", "preset"])
    def test_blocked_without_overfitting_gate_for_all_sources(self, session: Session, source_type: str):
        version, run = _make_strategy_and_run(
            session,
            started_hours_ago=100,
            source_type=source_type,
            seed_passing_gate=False,
        )
        _add_closed_trades(session, run.id, wins=5, losses=1)
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            min_dryrun_hours=72, min_total_trades=5, min_win_rate=0.4,
        ))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert result.reason == "overfitting_gate_missing"
        assert svc.promote_if_eligible(run.id) is False
        assert session.get(StrategyVersion, version.id).status == StrategyVersionStatus.PAPER_RUNNING.value

    def test_blocked_when_overfitting_gate_failed(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100, seed_passing_gate=False)
        _add_closed_trades(session, run.id, wins=5, losses=1)
        session.add(OverfittingGateEvaluation(
            strategy_id=version.strategy_id,
            strategy_version_id=version.id,
            dsl_hash=version.dsl_hash,
            passed=False,
            status="FAILED",
            verdict="OVERFIT_RISK",
            data_source_mode="exchange_live",
            timeframe="1d",
            n_trials=16,
            summary_metrics={"dsr": 0.21, "pbo": 0.72},
            blocking_reasons=["dsr_below_threshold", "pbo_above_threshold"],
        ))
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            min_dryrun_hours=72, min_total_trades=5, min_win_rate=0.4,
        ))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert result.reason.startswith("overfitting_gate_failed:")
        assert "dsr_below_threshold" in result.reason

    def test_blocked_when_dsl_hash_changed_after_gate_pass(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100, seed_passing_gate=False)
        _add_closed_trades(session, run.id, wins=5, losses=1)
        # Passing gate belongs to an older DSL hash, not version.dsl_hash ("abc")
        session.add(OverfittingGateEvaluation(
            strategy_id=version.strategy_id,
            strategy_version_id=version.id,
            dsl_hash="older-hash-before-edit",
            passed=True,
            status="PASSED",
            verdict="ROBUST",
            data_source_mode="exchange_live",
            timeframe="1d",
            n_trials=16,
            summary_metrics={},
            blocking_reasons=[],
        ))
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            min_dryrun_hours=72, min_total_trades=5, min_win_rate=0.4,
        ))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert result.reason == "overfitting_gate_missing"

    def test_blocked_when_gate_only_used_offline_benchmark(self, session: Session):
        version, run = _make_strategy_and_run(session, started_hours_ago=100, seed_passing_gate=False)
        _add_closed_trades(session, run.id, wins=5, losses=1)
        session.add(OverfittingGateEvaluation(
            strategy_id=version.strategy_id,
            strategy_version_id=version.id,
            dsl_hash=version.dsl_hash,
            passed=True,
            status="PASSED",
            verdict="ROBUST",
            data_source_mode="offline_benchmark",
            timeframe="1d",
            n_trials=16,
            summary_metrics={},
            blocking_reasons=[],
        ))
        session.commit()

        svc = StrategyPromotionService(session, criteria=PromotionCriteria(
            min_dryrun_hours=72, min_total_trades=5, min_win_rate=0.4,
        ))
        result = svc.evaluate_promotion(run.id)
        assert result.eligible is False
        assert result.reason == "overfitting_gate_offline_benchmark_only"
