"""Tests for FailureClusteringService with real ExecutionTrade data."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from app.domain.order import ExecutionTrade
from app.services.failure_clustering import FailureClusteringService, cluster_failures


def _utcnow():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _add_losing_trades(session: Session, n=10):
    now = _utcnow()
    for i in range(n):
        duration_min = 5 if i < 3 else 120  # first 3 are very short
        trade = ExecutionTrade(
            latest_ledger_event_id=uuid.uuid4(),
            source_system="freqtrade",
            source_trade_id=f"ft-fail-{i}",
            exchange="binance",
            symbol="BTC/USDT",
            side="long",
            profit_abs=-50.0 - i * 10,
            profit_pct=-0.03 - i * 0.005,
            status="closed",
            opened_at=now - timedelta(hours=i * 4),
            closed_at=now - timedelta(hours=i * 4) + timedelta(minutes=duration_min),
            last_synced_at=now,
        )
        session.add(trade)
    session.flush()


class TestFailureClusteringReal:
    @pytest.mark.asyncio
    async def test_summary_with_losing_trades(self, session: Session):
        _add_losing_trades(session, n=10)
        session.commit()

        svc = FailureClusteringService()
        result = await svc.get_summary()

        assert result["state"] == "healthy"
        assert result["total_loss_trades"] == 10
        assert result["total_loss_amount"] < 0
        assert len(result["clusters"]) > 0
        assert len(result["labels"]) > 0

    @pytest.mark.asyncio
    async def test_summary_empty_when_no_losses(self, session: Session):
        # Add only winning trades
        now = _utcnow()
        for i in range(5):
            trade = ExecutionTrade(
                latest_ledger_event_id=uuid.uuid4(),
                source_system="freqtrade",
                source_trade_id=f"ft-win-{i}",
                exchange="binance", symbol="BTC/USDT", side="long",
                profit_abs=50.0, profit_pct=0.03,
                status="closed",
                opened_at=now - timedelta(hours=i),
                closed_at=now - timedelta(hours=i) + timedelta(hours=1),
                last_synced_at=now,
            )
            session.add(trade)
        session.commit()

        svc = FailureClusteringService()
        result = await svc.get_summary()
        assert result["total_loss_trades"] == 0
        assert result["clusters"] == []

    @pytest.mark.asyncio
    async def test_summary_reports_leveraged_loss_in_percent(self, session: Session):
        """ExecutionTrade.profit_pct stores freqtrade's profit_ratio, so a -135% leveraged loss
        must be reported as -135.0. A magnitude test left it in ratio units and reported -1.35."""
        now = _utcnow()
        session.add(ExecutionTrade(
            latest_ledger_event_id=uuid.uuid4(),
            source_system="freqtrade",
            source_trade_id="ft-leveraged",
            exchange="binance", symbol="BTC/USDT", side="long",
            profit_abs=-135.0, profit_pct=-1.35,
            status="closed",
            opened_at=now - timedelta(hours=2),
            closed_at=now - timedelta(hours=1),
            last_synced_at=now,
        ))
        session.commit()

        svc = FailureClusteringService()
        result = await svc.get_summary()

        assert result["state"] == "healthy"
        assert any(
            c["avg_loss_pct"] == pytest.approx(-135.0, abs=1e-6)
            for c in result["clusters"]
        ), result["clusters"]
        assert not any(
            c["avg_loss_pct"] == pytest.approx(-1.35, abs=1e-6)
            for c in result["clusters"]
        ), result["clusters"]

    def test_cluster_failures_labels_correctly(self):
        trades = [
            {"trade_id": "t1", "profit_pct": -0.04, "profit_abs": -40.0},
            {"trade_id": "t2", "profit_pct": -0.02, "profit_abs": -20.0},
            {"trade_id": "t3", "profit_pct": -0.06, "profit_abs": -60.0},
        ]
        labels = {
            "t1": ["stop_too_close_to_liquidity_pool"],
            "t2": ["stop_too_close_to_liquidity_pool"],
            "t3": ["failed_due_to_news_shock"],
        }
        clusters = cluster_failures(trades, labels)
        assert len(clusters) == 2
        names = {c.cluster_name for c in clusters}
        assert "stop_too_close_to_liquidity_pool" in names
        assert "failed_due_to_news_shock" in names
        by_name = {c.cluster_name: c for c in clusters}
        # C1: total_loss is dollars, not the summed percentages (-0.06 / -0.06).
        assert by_name["stop_too_close_to_liquidity_pool"].total_loss == pytest.approx(-60.0, abs=1e-6)
        assert by_name["failed_due_to_news_shock"].total_loss == pytest.approx(-60.0, abs=1e-6)

    @pytest.mark.asyncio
    async def test_summary_reads_v3_paper_positions_and_isolates_tenant(self, session: Session):
        from app.domain.paper_signal import PaperSignalPosition
        from app.domain.signal import SignalIdentity
        from app.models.v3_execution import StrategyDeployment
        from app.services.failure_clustering import load_clusters, save_clusters

        now = _utcnow()
        strat_uuid = str(uuid.uuid4())
        dep = StrategyDeployment(
            tenant_id=2,
            name="Champion F Test",
            strategy_id=strat_uuid,
            dsl_snapshot={},
            symbols=["BTC/USDT"],
            timeframe="1h",
            broker_provider="paper",
            execution_mode="paper",
            status="active",
            capital_budget=1000.0,
        )
        session.add(dep)
        session.flush()

        samples = [
            # (tenant_id, source_type, pnl_usdt, pnl_pct, exit_reason, dur_min)
            (2, f"deployment:{dep.id}", -25.5, -5.1, "stop_loss", 15),
            (2, f"deployment:{dep.id}", -42.0, -8.4, "stop_loss", 180),
            (2, f"deployment:{dep.id}", -30.0, -10.0, "liquidation", 60),
            (2, f"deployment:{dep.id}", -12.5, -2.5, "paper_broker_close", 90),
            (2, f"deployment:{dep.id}", 35.0, 7.0, "take_profit", 120),  # winning trade ignored
            (4, "market_scanner", -99.0, -9.9, "stop_loss", 10),  # other tenant isolated
        ]
        for tid, src, pnl_usd, pnl_pct, reason, dur_min in samples:
            ident = SignalIdentity()
            session.add(ident)
            session.flush()
            session.add(
                PaperSignalPosition(
                    tenant_id=tid,
                    signal_id=ident.id,
                    symbol="ETH/USDT",
                    source_type=src,
                    side="long",
                    entry_price=3000.0,
                    current_price=2850.0,
                    exit_price=2850.0,
                    size_usdt=500.0,
                    status="closed",
                    exit_reason=reason,
                    pnl_pct=pnl_pct,
                    pnl_usdt=pnl_usd,
                    opened_at=now - timedelta(minutes=dur_min + 30),
                    closed_at=now - timedelta(minutes=30),
                )
            )
        session.commit()

        svc = FailureClusteringService()
        summary = await svc.get_summary(db=session, tenant_id=2)
        assert summary["state"] == "healthy"
        assert summary["total_loss_trades"] == 4
        assert summary["total_loss_amount"] == pytest.approx(-110.0, abs=0.01)
        cluster_names = {c["cluster_name"] for c in summary["clusters"]}
        assert "stop_too_close_to_liquidity_pool" in cluster_names
        assert "failed_due_to_news_shock" in cluster_names
        assert "liquidation_leverage_too_high" in cluster_names
        assert "signal_exit_whipsaw" in cluster_names
        assert all(c["strategy_id"] == strat_uuid for c in summary["clusters"])
        assert len(summary["regime_matrix"]) >= 4

        # Saving serialized dict clusters persists tenant_id and auto-resolved strategy_id
        saved = save_clusters(session, summary["clusters"], tenant_id=2)
        session.commit()
        assert len(saved) == len(summary["clusters"])
        loaded = load_clusters(session, tenant_id=2)
        assert len(loaded) == len(summary["clusters"])
        assert all(str(r.strategy_id) == strat_uuid for r in loaded)
        assert all(r.tenant_id == 2 for r in loaded)
        assert load_clusters(session, tenant_id=4) == []
