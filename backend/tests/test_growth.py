"""Growth Engine tests — schema safety, trade analysis, report building,
candidate generation, API integration, security boundaries.
"""
from __future__ import annotations

import inspect
import uuid
from datetime import datetime, timezone, timedelta
from typing import Literal

import pytest
from pydantic import ValidationError

from app.schemas.growth import (
    ConfirmCandidateResponse,
    DailyReviewRequest,
    Finding,
    GrowthReportData,
    GrowthReportResponse,
    RunReviewRequest,
    StrategyCandidateData,
    StrategyCandidateResponse,
    TradeMetrics,
)
from app.services.growth.trade_analyzer import compute_metrics
from app.services.growth.report_builder import generate_findings, generate_suggestions
from app.services.growth.candidate_generator import generate_candidate


# ══════════════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════════════

def _make_mock_trade(
    profit_pct=0.05, profit_abs=10.0, symbol="BTC/USDT",
    opened_at=None, closed_at=None, status="closed",
):
    class MockTrade:
        pass
    t = MockTrade()
    t.profit_pct = profit_pct
    t.profit_abs = profit_abs
    t.symbol = symbol
    t.status = status
    now = datetime.now(timezone.utc)
    t.opened_at = opened_at or (now - timedelta(hours=4))
    t.closed_at = closed_at or now
    return t


def _sample_dsl() -> dict:
    return {
        "schema_version": "2.5",
        "timeframe": "1d",
        "symbols": ["BTC/USDT"],
        "entry": {
            "logic": "AND",
            "rules": [
                {"type": "indicator_threshold", "indicator": "rsi", "operator": "lt", "value": 30, "params": {"period": 14}},
            ],
        },
        "exit": {
            "logic": "OR",
            "rules": [
                {"type": "indicator_threshold", "indicator": "rsi", "operator": "gt", "value": 70, "params": {"period": 14}},
            ],
        },
        "filters": [],
        "position_sizing": {"position_pct": 0.05},
        "risk": {
            "stoploss": -0.05,
            "max_open_trades": 3,
            "trailing_stop": False,
        },
    }


# ══════════════════════════════════════════════════════════════════════
# 1. Schema Safety
# ══════════════════════════════════════════════════════════════════════

class TestSchemas:
    def test_strategy_candidate_auto_execute_always_false(self):
        data = StrategyCandidateData(
            source_growth_report_id=uuid.uuid4(),
            source_strategy_version_id=uuid.uuid4(),
            candidate_dsl=_sample_dsl(),
            auto_execute=False,
        )
        assert data.auto_execute is False

    def test_strategy_candidate_auto_execute_rejects_true(self):
        with pytest.raises(ValidationError):
            StrategyCandidateData(
                source_growth_report_id=uuid.uuid4(),
                source_strategy_version_id=uuid.uuid4(),
                candidate_dsl=_sample_dsl(),
                auto_execute=True,
            )

    def test_strategy_candidate_default_status_draft(self):
        data = StrategyCandidateData(
            source_growth_report_id=uuid.uuid4(),
            source_strategy_version_id=uuid.uuid4(),
            candidate_dsl=_sample_dsl(),
        )
        assert data.status == "draft"
        assert data.auto_execute is False

    def test_trade_metrics_defaults(self):
        m = TradeMetrics()
        assert m.total_trades == 0
        assert m.win_rate == 0.0
        assert m.symbols_traded == []

    def test_finding_schema(self):
        f = Finding(category="strength", description="High win rate")
        assert f.category == "strength"
        assert f.evidence == {}

    def test_daily_review_request_bounds(self):
        r = DailyReviewRequest(days=1)
        assert r.days == 1
        with pytest.raises(ValidationError):
            DailyReviewRequest(days=0)
        with pytest.raises(ValidationError):
            DailyReviewRequest(days=31)


# ══════════════════════════════════════════════════════════════════════
# 2. Trade Analyzer
# ══════════════════════════════════════════════════════════════════════

class TestTradeAnalyzer:
    def test_empty_trades(self):
        m = compute_metrics([])
        assert m.total_trades == 0
        assert m.win_rate == 0.0

    def test_all_winners(self):
        trades = [_make_mock_trade(profit_pct=0.05, profit_abs=10) for _ in range(5)]
        m = compute_metrics(trades)
        assert m.total_trades == 5
        assert m.win_count == 5
        assert m.loss_count == 0
        assert m.win_rate == 1.0

    def test_mixed_trades(self):
        trades = [
            _make_mock_trade(profit_pct=0.10, profit_abs=20),
            _make_mock_trade(profit_pct=-0.05, profit_abs=-10),
            _make_mock_trade(profit_pct=0.0, profit_abs=0),
        ]
        m = compute_metrics(trades)
        assert m.total_trades == 3
        assert m.win_count == 1
        assert m.loss_count == 1
        assert m.breakeven_count == 1
        assert m.total_pnl == 10.0

    def test_pct_fields_are_percentage_points(self):
        """`profit_pct` arrives as a ratio; every TradeMetrics.*_pct is percentage points.

        Rendering a ratio with a `%` suffix understates the number by 100x, and
        the report/candidate thresholds (10.0, 15.0, 2.0) are written in points.
        """
        trades = [
            _make_mock_trade(profit_pct=0.10, profit_abs=20),
            _make_mock_trade(profit_pct=-0.05, profit_abs=-10),
        ]
        m = compute_metrics(trades)
        assert m.best_trade_pct == pytest.approx(10.0)
        assert m.worst_trade_pct == pytest.approx(-5.0)
        assert m.avg_profit_pct == pytest.approx(10.0)
        assert m.avg_loss_pct == pytest.approx(-5.0)
        assert m.max_drawdown_pct == pytest.approx(5.0)

    def test_max_drawdown_pct_is_the_worst_single_trade(self):
        """No starting equity reaches compute_metrics, so this is not a curve drawdown."""
        trades = [
            _make_mock_trade(profit_pct=0.20, profit_abs=40),
            _make_mock_trade(profit_pct=-0.08, profit_abs=-16),
            _make_mock_trade(profit_pct=-0.03, profit_abs=-6),
        ]
        m = compute_metrics(trades)
        assert m.max_drawdown_pct == pytest.approx(abs(m.worst_trade_pct))

    def test_profit_factor_weights_by_currency_not_percentage(self):
        """Gross profit over gross loss in currency.

        A percentage sum gives a $10,000 win at +0.5% the same weight as a $100 win
        at +0.5%; the currency ratio is the definition every trading desk uses.
        """
        trades = [
            _make_mock_trade(profit_pct=0.005, profit_abs=10_000),
            _make_mock_trade(profit_pct=0.005, profit_abs=100),
            _make_mock_trade(profit_pct=-0.05, profit_abs=-5_050),
        ]
        m = compute_metrics(trades)
        assert m.profit_factor == pytest.approx(10_100 / 5_050)

    def test_profit_factor_is_none_without_a_losing_trade(self):
        """Gross profit over zero gross loss is undefined, and 0.0 reads as 'no profit'."""
        trades = [_make_mock_trade(profit_pct=0.05, profit_abs=10) for _ in range(4)]
        m = compute_metrics(trades)
        assert m.profit_factor is None

        findings = generate_findings(m)
        assert any("profit factor is undefined" in f.description for f in findings)

    def test_persisted_zero_profit_factor_is_not_a_losing_strategy(self):
        """Reports persisted before this field became optional used 0.0 as 'undefined'."""
        m = TradeMetrics(total_trades=6, win_count=6, win_rate=1.0, profit_factor=0.0)
        findings = generate_findings(m)
        assert not any(f.category == "risk" and "Profit factor" in f.description for f in findings)

    def test_symbols_tracked(self):
        trades = [
            _make_mock_trade(symbol="BTC/USDT"),
            _make_mock_trade(symbol="ETH/USDT"),
            _make_mock_trade(symbol="BTC/USDT"),
        ]
        m = compute_metrics(trades)
        assert m.symbols_traded == ["BTC/USDT", "ETH/USDT"]

    def test_hold_duration_calculated(self):
        now = datetime.now(timezone.utc)
        trades = [_make_mock_trade(
            opened_at=now - timedelta(hours=2),
            closed_at=now,
        )]
        m = compute_metrics(trades)
        assert abs(m.avg_hold_duration_hours - 2.0) < 0.1


# ══════════════════════════════════════════════════════════════════════
# 3. Report Builder
# ══════════════════════════════════════════════════════════════════════

class TestReportBuilder:
    def test_no_trades_finding(self):
        m = TradeMetrics()
        findings = generate_findings(m)
        assert len(findings) == 1
        assert findings[0].category == "pattern"
        assert "No trades" in findings[0].description

    def test_high_win_rate_strength(self):
        m = TradeMetrics(total_trades=10, win_count=7, win_rate=0.7)
        findings = generate_findings(m)
        categories = [f.category for f in findings]
        assert "strength" in categories

    def test_low_win_rate_weakness(self):
        m = TradeMetrics(total_trades=10, win_count=2, win_rate=0.2)
        findings = generate_findings(m)
        categories = [f.category for f in findings]
        assert "weakness" in categories

    def test_high_drawdown_risk(self):
        m = TradeMetrics(total_trades=5, max_drawdown_pct=15.0)
        findings = generate_findings(m)
        categories = [f.category for f in findings]
        assert "risk" in categories

    def test_suggestions_for_drawdown(self):
        m = TradeMetrics(total_trades=5, max_drawdown_pct=15.0)
        findings = [Finding(category="risk", description="High max drawdown at 15.0%")]
        suggestions = generate_suggestions(m, findings)
        assert any("stop-loss" in s.lower() or "drawdown" in s.lower() for s in suggestions)

    def test_suggestions_for_losing_strategy(self):
        m = TradeMetrics(total_trades=10, profit_factor=0.5)
        findings = []
        suggestions = generate_suggestions(m, findings)
        assert any("losing" in s.lower() or "net" in s.lower() for s in suggestions)


# ══════════════════════════════════════════════════════════════════════
# 4. Candidate Generator
# ══════════════════════════════════════════════════════════════════════

class TestCandidateGenerator:
    def test_generate_candidate_auto_execute_false(self):
        dsl = _sample_dsl()
        m = TradeMetrics(total_trades=10, win_count=3, win_rate=0.3, max_drawdown_pct=12.0)
        findings = [Finding(category="risk", description="High drawdown")]
        c = generate_candidate(uuid.uuid4(), uuid.uuid4(), dsl, m, findings)
        assert c.auto_execute is False
        assert c.status == "draft"

    def test_generate_candidate_tightens_stoploss_on_drawdown(self):
        dsl = _sample_dsl()
        m = TradeMetrics(total_trades=10, max_drawdown_pct=12.0)
        findings = [Finding(category="risk", description="High drawdown")]
        c = generate_candidate(uuid.uuid4(), uuid.uuid4(), dsl, m, findings)
        new_sl = c.candidate_dsl.get("risk", {}).get("stoploss")
        assert new_sl is not None
        assert new_sl > -0.05  # tighter than original -0.05

    def test_generate_candidate_has_rationale(self):
        dsl = _sample_dsl()
        m = TradeMetrics(total_trades=10, win_rate=0.3, profit_factor=0.8)
        findings = [
            Finding(category="weakness", description="Low win rate"),
            Finding(category="risk", description="Net losing"),
        ]
        c = generate_candidate(uuid.uuid4(), uuid.uuid4(), dsl, m, findings)
        assert "Low win rate" in c.rationale

    def test_generate_candidate_reduces_trades_on_loss(self):
        dsl = _sample_dsl()
        m = TradeMetrics(total_trades=10, profit_factor=0.5)
        findings = []
        c = generate_candidate(uuid.uuid4(), uuid.uuid4(), dsl, m, findings)
        new_mot = c.candidate_dsl.get("risk", {}).get("max_open_trades")
        assert new_mot is not None
        assert new_mot < 3


# ══════════════════════════════════════════════════════════════════════
# 5. API Integration
# ══════════════════════════════════════════════════════════════════════

def _attributable_closed_trade(session, version, *, profit_abs=-12.5, profit_pct=-0.03):
    """A closed ExecutionTrade whose run identifies *version*."""
    from app.domain.execution import StrategyRun
    from app.domain.order import ExecutionTrade

    now = datetime.now(timezone.utc)
    run = StrategyRun(
        strategy_version_id=version.id,
        mode="dry_run",
        status="running",
        started_at=now - timedelta(hours=5),
    )
    session.add(run)
    session.flush()
    trade = ExecutionTrade(
        latest_ledger_event_id=uuid.uuid4(),
        strategy_run_id=run.id,
        source_system="freqtrade",
        source_trade_id=f"growth-{uuid.uuid4()}",
        exchange="binance",
        symbol="BTC/USDT",
        side="long",
        profit_abs=profit_abs,
        profit_pct=profit_pct,
        status="closed",
        opened_at=now - timedelta(hours=4),
        closed_at=now - timedelta(minutes=5),
    )
    session.add(trade)
    session.commit()
    return trade


def _closed_paper_position(session, *, pnl_pct=4.0):
    """A closed row of the paper ledger, which never writes ExecutionTrade."""
    from app.domain.paper_signal import PaperSignalPosition
    from app.domain.signal import SignalIdentity

    identity = SignalIdentity(id=uuid.uuid4())
    session.add(identity)
    session.flush()
    now = datetime.now(timezone.utc)
    position = PaperSignalPosition(
        signal_id=identity.id,
        symbol="ETH/USDT",
        source_type="ai_research",
        side="long",
        entry_price=100.0,
        current_price=100.0,
        status="closed",
        pnl_pct=pnl_pct,
        pnl_usdt=pnl_pct * 10.0,
        exit_reason="manual_close",
        opened_at=now - timedelta(hours=3),
        closed_at=now - timedelta(minutes=10),
    )
    session.add(position)
    session.commit()
    return position


class TestGrowthAPI:
    def test_daily_review_creates_report(self, client):
        resp = client.post("/api/growth/reports/daily-review", json={"days": 1})
        assert resp.status_code == 201
        data = resp.json()
        assert data["report_type"] == "daily_review"
        assert "id" in data

    def test_list_reports_empty(self, client):
        resp = client.get("/api/growth/reports")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_get_report_not_found(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.get(f"/api/growth/reports/{fake_id}")
        assert resp.status_code == 404

    def test_get_report_after_creation(self, client):
        create_resp = client.post("/api/growth/reports/daily-review", json={"days": 1})
        assert create_resp.status_code == 201
        report_id = create_resp.json()["id"]
        get_resp = client.get(f"/api/growth/reports/{report_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["id"] == report_id

    def test_run_review_missing_run_returns_404(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.post("/api/growth/reports/run-review", json={"strategy_run_id": fake_id})
        assert resp.status_code == 404

    def test_list_candidates_empty(self, client):
        resp = client.get("/api/growth/candidates")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_get_candidate_not_found(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.get(f"/api/growth/candidates/{fake_id}")
        assert resp.status_code == 404

    def test_daily_review_links_version_and_generates_candidate(self, client, session):
        from app.domain.strategy import StrategyV2, StrategyVersion

        strategy = StrategyV2(name="growth-src", strategy_type="dsl", source_type="manual", status="active")
        session.add(strategy)
        session.flush()
        version = StrategyVersion(
            strategy_id=strategy.id,
            version_no=1,
            status="backtested",
            dsl_version="2.5",
            rule_dsl={
                "schema_version": "2.5",
                "timeframe": "15m",
                "symbols": ["BTC/USDT"],
                "entry": {"logic": "AND", "rules": []},
                "exit": {"logic": "OR", "rules": []},
                "risk": {"stoploss": -0.08, "max_open_trades": 1, "trailing_stop": False},
            },
            dsl_hash="growth-test",
            created_by="test",
        )
        session.add(version)
        session.commit()
        _attributable_closed_trade(session, version)

        created = client.post("/api/growth/reports/daily-review", json={"days": 1})
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["strategy_version_id"] == str(version.id)

        generated = client.post(f"/api/growth/candidates/generate/{body['id']}")
        assert generated.status_code == 201, generated.text
        candidate = generated.json()
        assert candidate["source_strategy_version_id"] == str(version.id)
        assert isinstance(candidate["candidate_dsl"], dict)
        assert candidate["candidate_dsl"].get("risk", {}).get("stoploss") is not None

    def test_daily_review_counts_both_ledgers(self, client, session):
        """The paper ledger is disjoint from execution_trades and must never be dropped."""
        from app.domain.strategy import StrategyV2, StrategyVersion

        strategy = StrategyV2(name="growth-mixed", strategy_type="dsl", source_type="manual", status="active")
        session.add(strategy)
        session.flush()
        version = StrategyVersion(
            strategy_id=strategy.id,
            version_no=1,
            status="backtested",
            dsl_version="2.5",
            rule_dsl=_sample_dsl(),
            dsl_hash="growth-mixed",
            created_by="test",
        )
        session.add(version)
        session.commit()
        _attributable_closed_trade(session, version, profit_abs=-12.5, profit_pct=-0.03)
        _closed_paper_position(session, pnl_pct=4.0)

        created = client.post("/api/growth/reports/daily-review", json={"days": 1})
        assert created.status_code == 201, created.text
        metrics = created.json()["metrics"]
        assert metrics["total_trades"] == 2
        assert metrics["win_count"] == 1
        assert metrics["loss_count"] == 1

    def test_daily_review_without_attributable_trades_refuses_candidate(self, client, session):
        """Trades that identify no strategy version must not borrow an unrelated one."""
        from app.domain.strategy import StrategyV2, StrategyVersion

        strategy = StrategyV2(name="growth-unrelated", strategy_type="dsl", source_type="manual", status="active")
        session.add(strategy)
        session.flush()
        version = StrategyVersion(
            strategy_id=strategy.id,
            version_no=1,
            status="backtested",
            dsl_version="2.5",
            rule_dsl=_sample_dsl(),
            dsl_hash="growth-unrelated",
            created_by="test",
        )
        session.add(version)
        session.commit()
        _closed_paper_position(session, pnl_pct=4.0)

        created = client.post("/api/growth/reports/daily-review", json={"days": 1})
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["metrics"]["total_trades"] == 1
        assert body["strategy_version_id"] is None

        generated = client.post(f"/api/growth/candidates/generate/{body['id']}")
        assert generated.status_code == 400
        assert "strategy_version_id" in generated.json()["detail"]

    def test_generate_candidate_missing_report_returns_400(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.post(f"/api/growth/candidates/generate/{fake_id}")
        assert resp.status_code == 400

    def test_legacy_unit_report_cannot_generate_candidate(self, client, session):
        """A report persisted before the percentage-point conversion must be refused.

        Its `*_pct` fields may still hold fractions, and the suggestion thresholds
        compare against percentage points — reading it would tighten or loosen a
        strategy on a false basis.
        """
        from app.domain.growth import GrowthReport
        from app.domain.strategy import StrategyV2, StrategyVersion

        strategy = StrategyV2(name="growth-legacy", strategy_type="dsl", source_type="manual", status="active")
        session.add(strategy)
        session.flush()
        version = StrategyVersion(
            strategy_id=strategy.id,
            version_no=1,
            status="backtested",
            dsl_version="2.5",
            rule_dsl={
                "schema_version": "2.5",
                "timeframe": "15m",
                "symbols": ["BTC/USDT"],
                "entry": {"logic": "AND", "rules": []},
                "exit": {"logic": "OR", "rules": []},
                "risk": {"stoploss": -0.08, "max_open_trades": 1, "trailing_stop": False},
            },
            dsl_hash="growth-legacy",
            created_by="test",
        )
        session.add(version)
        session.commit()
        _attributable_closed_trade(session, version)

        created = client.post("/api/growth/reports/daily-review", json={"days": 1})
        assert created.status_code == 201, created.text
        report_id = created.json()["id"]

        report = session.get(GrowthReport, uuid.UUID(report_id))
        assert report is not None
        metrics = dict(report.metrics or {})
        assert metrics.pop("pct_unit", None) == "percentage_points"
        report.metrics = metrics
        session.commit()

        generated = client.post(f"/api/growth/candidates/generate/{report_id}")
        assert generated.status_code == 400, generated.text
        assert "percentage" in generated.json()["detail"]


# ══════════════════════════════════════════════════════════════════════
# 6. Security Boundaries
# ══════════════════════════════════════════════════════════════════════

class TestSecurityBoundary:
    def test_growth_service_has_no_command_bus_import(self):
        from app.services.growth import growth_service
        src = inspect.getsource(growth_service)
        for forbidden in ["CommandBus", "TradeIntent", "FreqtradeAdapter"]:
            assert forbidden not in src, f"growth_service must not reference {forbidden}"

    def test_growth_service_has_no_docker_import(self):
        from app.services.growth import growth_service
        src = inspect.getsource(growth_service)
        assert "import docker" not in src

    def test_candidate_generator_no_execution_imports(self):
        from app.services.growth import candidate_generator
        src = inspect.getsource(candidate_generator)
        for forbidden in ["CommandBus", "TradeIntent", "FreqtradeAdapter", "RiskEngine"]:
            assert forbidden not in src, f"candidate_generator must not reference {forbidden}"

    def test_growth_service_literal_safety(self):
        from typing import get_type_hints
        from app.services.growth.growth_service import GrowthService
        hints = get_type_hints(GrowthService, include_extras=True)
        assert hints.get("can_live_trade") == Literal[False]
        assert hints.get("auto_execute") == Literal[False]
        assert hints.get("requires_human_confirm") == Literal[True]

    def test_router_has_no_forbidden_imports(self):
        from app.routers import growth
        src = inspect.getsource(growth)
        for forbidden in ["CommandBus", "TradeIntent", "FreqtradeAdapter", "RiskEngine"]:
            assert forbidden not in src, f"growth router must not reference {forbidden}"
