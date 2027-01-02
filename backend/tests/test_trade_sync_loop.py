"""Tests for TradeSyncLoop background task."""
import asyncio
import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, AsyncMock, MagicMock

import pytest
from sqlalchemy.orm import Session

from app.domain.execution import StrategyRun, FreqtradeRun
from app.domain.ledger import ExecutionLedgerEvent
from app.repositories.ledger_repository import LedgerRepository
from app.workers.trade_sync_loop import TradeSyncLoop, _utcnow


def _make_ft_run(session: Session, status="running", heartbeat_ago_s: int = 10) -> FreqtradeRun:
    run = StrategyRun(
        strategy_version_id=uuid.uuid4(),
        mode="dry_run",
        status="running",
    )
    session.add(run)
    session.flush()

    ft_run = FreqtradeRun(
        strategy_run_id=run.id,
        config_path="/tmp/config.json",
        rules_path="/tmp/rules.json",
        rule_package_hash="abc123",
        status=status,
        api_base_url="http://localhost:8080",
        last_heartbeat_at=_utcnow() - timedelta(seconds=heartbeat_ago_s),
    )
    session.add(ft_run)
    session.flush()
    return ft_run


class TestTradeSyncLoop:
    @pytest.mark.asyncio
    async def test_starts_and_stops(self):
        loop = TradeSyncLoop(sync_interval_s=0.1, enabled=True)
        await loop.start()
        assert loop._task is not None
        await asyncio.sleep(0.15)
        await loop.stop()
        assert loop._task is None

    @pytest.mark.asyncio
    async def test_disabled(self):
        loop = TradeSyncLoop(enabled=False)
        await loop.start()
        assert loop._task is None

    def test_get_active_runs(self, session: Session):
        ft_running = _make_ft_run(session, status="running")
        ft_degraded = _make_ft_run(session, status="degraded")
        ft_stopped = _make_ft_run(session, status="stopped")
        session.commit()

        loop = TradeSyncLoop()
        active = loop._get_active_runs(session)
        active_ids = {r.id for r in active}
        assert ft_running.id in active_ids
        assert ft_degraded.id in active_ids
        assert ft_stopped.id not in active_ids

    @pytest.mark.asyncio
    async def test_heartbeat_failure_degrades_run(self, session: Session):
        ft_run = _make_ft_run(session, status="running", heartbeat_ago_s=60)
        session.commit()

        loop = TradeSyncLoop(heartbeat_stale_s=30)

        with patch("app.workers.trade_sync_loop.FreqtradeClient") as mock_cls:
            mock_client = mock_cls.return_value
            mock_client.ping = AsyncMock(return_value={"error": "timeout"})
            mock_cls.is_success = lambda x: "error" not in x

            loop._handle_heartbeat_failure(session, ft_run)
            session.commit()

        refreshed = session.get(FreqtradeRun, ft_run.id)
        assert refreshed.status == "degraded"

        # Verify ledger event was written
        from sqlalchemy import select
        events = list(session.scalars(
            select(ExecutionLedgerEvent).where(
                ExecutionLedgerEvent.freqtrade_run_id == ft_run.id
            )
        ).all())
        assert len(events) == 1
        assert events[0].event_type == "FREQTRADE_RUN_DEGRADED"

    def test_no_double_degrade(self, session: Session):
        """Already degraded run should not generate duplicate events."""
        ft_run = _make_ft_run(session, status="degraded", heartbeat_ago_s=60)
        session.commit()

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        loop._handle_heartbeat_failure(session, ft_run)
        session.commit()

        # Should still be degraded, no new event
        from sqlalchemy import select
        events = list(session.scalars(
            select(ExecutionLedgerEvent).where(
                ExecutionLedgerEvent.freqtrade_run_id == ft_run.id
            )
        ).all())
        assert len(events) == 0  # not written because already degraded


class TestCircuitBreakerIntegration:
    """Circuit breaker auto-trigger via TradeSyncLoop."""

    def test_circuit_breaker_triggers_emergency_stop(self, session: Session):
        """When daily loss exceeds threshold, emergency_stop command is submitted."""
        from app.domain.execution import StrategyRun
        from app.domain.command import CommandBusCommand

        run = StrategyRun(
            strategy_version_id=uuid.uuid4(),
            mode="live_small",
            status="running",
        )
        session.add(run)
        session.flush()

        ft_run = FreqtradeRun(
            strategy_run_id=run.id,
            config_path="/tmp/config.json",
            rules_path="/tmp/rules.json",
            rule_package_hash="abc",
            status="running",
            api_base_url="http://localhost:8080",
            last_heartbeat_at=_utcnow(),
        )
        session.add(ft_run)
        session.flush()

        # Add losing trades today that exceed 3% daily loss
        today_start = _utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        ledger = LedgerRepository(session)
        for i in range(5):
            now = _utcnow()
            payload = {"profit_abs": -100.0, "profit_ratio": -0.01, "trade_id": f"loss-{i}"}
            event_hash = LedgerRepository.compute_event_hash(
                "freqtrade", f"loss-{ft_run.id}-{i}", "FREQTRADE_TRADE_CLOSED", payload, now,
            )
            evt = ExecutionLedgerEvent(
                id=uuid.uuid4(), event_time=now,
                event_type="FREQTRADE_TRADE_CLOSED",
                source_system="freqtrade",
                source_event_id=f"loss-{ft_run.id}-{i}",
                event_hash=event_hash,
                strategy_run_id=run.id,
                freqtrade_run_id=ft_run.id,
                normalized_payload=payload,
            )
            ledger.append(evt)
        session.commit()

        # Run circuit breaker check
        loop = TradeSyncLoop(heartbeat_stale_s=30)
        loop._check_circuit_breaker(session, ft_run)
        session.commit()

        # Verify emergency_stop command was submitted
        from sqlalchemy import select
        cmds = list(session.scalars(
            select(CommandBusCommand).where(
                CommandBusCommand.command_type == "emergency_stop"
            )
        ).all())
        assert len(cmds) == 1
        assert cmds[0].payload["trigger"] == "circuit_breaker"
        assert cmds[0].payload["freqtrade_run_id"] == str(ft_run.id)

        # Verify CIRCUIT_BREAKER_TRIPPED ledger event
        cb_events = list(session.scalars(
            select(ExecutionLedgerEvent).where(
                ExecutionLedgerEvent.event_type == "CIRCUIT_BREAKER_TRIPPED"
            )
        ).all())
        assert len(cb_events) == 1

    def test_circuit_breaker_not_triggered_below_threshold(self, session: Session):
        """Small losses don't trigger circuit breaker."""
        from app.domain.execution import StrategyRun
        from app.domain.command import CommandBusCommand

        run = StrategyRun(
            strategy_version_id=uuid.uuid4(),
            mode="dry_run",
            status="running",
        )
        session.add(run)
        session.flush()

        ft_run = FreqtradeRun(
            strategy_run_id=run.id,
            config_path="/tmp/config.json",
            rules_path="/tmp/rules.json",
            rule_package_hash="abc",
            status="running",
            api_base_url="http://localhost:8080",
            last_heartbeat_at=_utcnow(),
        )
        session.add(ft_run)
        session.flush()

        # Add small winning trades
        ledger = LedgerRepository(session)
        now = _utcnow()
        payload = {"profit_abs": 50.0, "profit_ratio": 0.005, "trade_id": "win-0"}
        event_hash = LedgerRepository.compute_event_hash(
            "freqtrade", f"win-{ft_run.id}-0", "FREQTRADE_TRADE_CLOSED", payload, now,
        )
        evt = ExecutionLedgerEvent(
            id=uuid.uuid4(), event_time=now,
            event_type="FREQTRADE_TRADE_CLOSED",
            source_system="freqtrade",
            source_event_id=f"win-{ft_run.id}-0",
            event_hash=event_hash,
            strategy_run_id=run.id,
            normalized_payload=payload,
        )
        ledger.append(evt)
        session.commit()

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        loop._check_circuit_breaker(session, ft_run)
        session.commit()

        # No emergency_stop submitted
        from sqlalchemy import select
        cmds = list(session.scalars(
            select(CommandBusCommand).where(
                CommandBusCommand.command_type == "emergency_stop"
            )
        ).all())
        assert len(cmds) == 0

    def test_circuit_breaker_idempotent_per_day(self, session: Session):
        """Same-day circuit breaker only submits one command."""
        from app.domain.execution import StrategyRun
        from app.domain.command import CommandBusCommand

        run = StrategyRun(
            strategy_version_id=uuid.uuid4(),
            mode="live_small",
            status="running",
        )
        session.add(run)
        session.flush()

        ft_run = FreqtradeRun(
            strategy_run_id=run.id,
            config_path="/tmp/config.json",
            rules_path="/tmp/rules.json",
            rule_package_hash="abc",
            status="running",
            api_base_url="http://localhost:8080",
            last_heartbeat_at=_utcnow(),
        )
        session.add(ft_run)
        session.flush()

        # Add big losses
        ledger = LedgerRepository(session)
        for i in range(5):
            now = _utcnow()
            payload = {"profit_abs": -100.0, "profit_ratio": -0.01, "trade_id": f"l-{i}"}
            event_hash = LedgerRepository.compute_event_hash(
                "freqtrade", f"l2-{ft_run.id}-{i}", "FREQTRADE_TRADE_CLOSED", payload, now,
            )
            evt = ExecutionLedgerEvent(
                id=uuid.uuid4(), event_time=now,
                event_type="FREQTRADE_TRADE_CLOSED",
                source_system="freqtrade",
                source_event_id=f"l2-{ft_run.id}-{i}",
                event_hash=event_hash,
                strategy_run_id=run.id,
                normalized_payload=payload,
            )
            ledger.append(evt)
        session.commit()

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        loop._check_circuit_breaker(session, ft_run)
        session.commit()
        # Call again — should not create second command
        loop._check_circuit_breaker(session, ft_run)
        session.commit()

        from sqlalchemy import select
        cmds = list(session.scalars(
            select(CommandBusCommand).where(
                CommandBusCommand.command_type == "emergency_stop"
            )
        ).all())
        assert len(cmds) == 1  # Idempotent


class TestCircuitBreakerBudget:
    """The capital pool owns the budget and the daily loss limit; nothing is invented."""

    @staticmethod
    def _make_pool(session: Session, *, total_budget: float, max_daily_loss_pct: float):
        from app.domain.risk import CapitalPool

        pool = CapitalPool(
            name="cb-pool", pool_type="live_small", currency="USDT",
            total_budget=total_budget, max_position_pct_per_trade=0.02,
            max_total_exposure_pct=0.5, max_daily_loss_pct=max_daily_loss_pct,
            max_drawdown_pct=0.15,
        )
        session.add(pool)
        session.flush()
        return pool

    @staticmethod
    def _make_run(session: Session, pool=None):
        run = StrategyRun(
            strategy_version_id=uuid.uuid4(),
            mode="live_small",
            status="running",
            capital_pool_id=pool.id if pool is not None else None,
        )
        session.add(run)
        session.flush()
        ft_run = FreqtradeRun(
            strategy_run_id=run.id,
            config_path="/tmp/config.json",
            rules_path="/tmp/rules.json",
            rule_package_hash="abc",
            status="running",
            api_base_url="http://localhost:8080",
            last_heartbeat_at=_utcnow(),
        )
        session.add(ft_run)
        session.flush()
        return run, ft_run

    @staticmethod
    def _add_closed(session: Session, run, ft_run, events, *, prefix: str = "cb") -> None:
        """*events* is a list of ``(event_time, profit_abs)`` in insertion order."""
        ledger = LedgerRepository(session)
        for i, (when, profit) in enumerate(events):
            payload = {
                "profit_abs": profit, "profit_ratio": profit / 1000.0,
                "trade_id": f"{prefix}-{i}",
            }
            event_hash = LedgerRepository.compute_event_hash(
                "freqtrade", f"{prefix}-{ft_run.id}-{i}", "FREQTRADE_TRADE_CLOSED",
                payload, when,
            )
            ledger.append(ExecutionLedgerEvent(
                id=uuid.uuid4(),
                event_time=when,
                event_type="FREQTRADE_TRADE_CLOSED",
                source_system="freqtrade",
                source_event_id=f"{prefix}-{ft_run.id}-{i}",
                event_hash=event_hash,
                strategy_run_id=run.id,
                freqtrade_run_id=ft_run.id,
                normalized_payload=payload,
            ))
        session.commit()

    @staticmethod
    def _stop_commands(session: Session):
        from sqlalchemy import select

        from app.domain.command import CommandBusCommand

        return list(session.scalars(
            select(CommandBusCommand).where(
                CommandBusCommand.command_type == "emergency_stop"
            )
        ).all())

    def test_pool_daily_loss_limit_is_honoured(self, session: Session):
        pool = self._make_pool(session, total_budget=1_000.0, max_daily_loss_pct=0.10)
        run, ft_run = self._make_run(session, pool)
        now = _utcnow()
        self._add_closed(session, run, ft_run, [
            (now - timedelta(seconds=2), -49.5),
            (now - timedelta(seconds=1), -49.5),
        ])

        TradeSyncLoop(heartbeat_stale_s=30)._check_circuit_breaker(session, ft_run)
        session.commit()

        # 9.9% of a 1,000 budget is below the pool's own 10% limit; the 3% default
        # would have stopped a run the tenant configured to allow it.
        assert self._stop_commands(session) == []

    def test_pool_budget_is_used_instead_of_a_fabricated_default(self, session: Session):
        pool = self._make_pool(session, total_budget=1_000.0, max_daily_loss_pct=0.03)
        run, ft_run = self._make_run(session, pool)
        now = _utcnow()
        self._add_closed(session, run, ft_run, [
            (now - timedelta(seconds=2), -25.0),
            (now - timedelta(seconds=1), -25.0),
        ])

        TradeSyncLoop(heartbeat_stale_s=30)._check_circuit_breaker(session, ft_run)
        session.commit()

        cmds = self._stop_commands(session)
        assert len(cmds) == 1
        # -50 on a 1,000 budget is 5% (a fabricated 10,000 budget would report 0.5%).
        assert cmds[0].payload["daily_loss_pct"] == pytest.approx(0.05)

    def test_no_pool_does_not_fabricate_a_budget(self, session: Session):
        run, ft_run = self._make_run(session, None)
        now = _utcnow()
        self._add_closed(session, run, ft_run, [
            (now - timedelta(seconds=2), -250.0),
            (now - timedelta(seconds=1), -250.0),
        ])

        TradeSyncLoop(heartbeat_stale_s=30)._check_circuit_breaker(session, ft_run)
        session.commit()

        # Without a budget the loss share of equity is unmeasurable; -500 would have
        # been 5% of an invented 10,000.
        assert self._stop_commands(session) == []

    def test_consecutive_losses_still_stop_without_a_pool(self, session: Session):
        run, ft_run = self._make_run(session, None)
        now = _utcnow()
        self._add_closed(session, run, ft_run, [
            (now - timedelta(seconds=5 - i), -1.0) for i in range(5)
        ])

        TradeSyncLoop(heartbeat_stale_s=30)._check_circuit_breaker(session, ft_run)
        session.commit()

        cmds = self._stop_commands(session)
        assert len(cmds) == 1
        assert cmds[0].payload["consecutive_losses"] == 5
        # The budget-dependent share was never measured, so it is not reported as 0.0.
        assert cmds[0].payload["daily_loss_pct"] is None

    def test_consecutive_losses_follow_event_time_not_row_order(self, session: Session):
        pool = self._make_pool(session, total_budget=1_000_000.0, max_daily_loss_pct=0.5)
        run, ft_run = self._make_run(session, pool)
        now = _utcnow()
        # Inserted newest-first: the row order ends with five losses, the event order
        # ends with a win, so the streak is broken.
        self._add_closed(session, run, ft_run, [
            (now - timedelta(seconds=1), 10.0),
            (now - timedelta(seconds=10), -1.0),
            (now - timedelta(seconds=9), -1.0),
            (now - timedelta(seconds=8), -1.0),
            (now - timedelta(seconds=7), -1.0),
            (now - timedelta(seconds=6), -1.0),
        ])

        TradeSyncLoop(heartbeat_stale_s=30)._check_circuit_breaker(session, ft_run)
        session.commit()

        assert self._stop_commands(session) == []


class TestAccountRiskStatePublication:
    """D3: the sync loop is the producer that makes the fraction-of-equity guard live."""

    @staticmethod
    def _make_run(session: Session, *, api_base_url: str, tenant_id: int | None = None):
        run = StrategyRun(
            strategy_version_id=uuid.uuid4(),
            mode="dry_run",
            status="running",
            tenant_id=tenant_id,
        )
        session.add(run)
        session.flush()
        ft_run = FreqtradeRun(
            strategy_run_id=run.id,
            tenant_id=tenant_id,
            config_path="/tmp/config.json",
            rules_path="/tmp/rules.json",
            rule_package_hash="abc123",
            status="running",
            api_base_url=api_base_url,
            last_heartbeat_at=_utcnow(),
        )
        session.add(ft_run)
        session.flush()
        return run, ft_run

    @staticmethod
    def _add_closed(session: Session, run, ft_run, profits, *, prefix: str = "risk") -> None:
        ledger = LedgerRepository(session)
        base = _utcnow()
        n = len(profits)
        for i, profit in enumerate(profits):
            when = base - timedelta(seconds=(n - i))  # strictly increasing
            payload = {"profit_abs": profit, "trade_id": f"{prefix}-{i}"}
            event_hash = LedgerRepository.compute_event_hash(
                "freqtrade", f"{prefix}-{ft_run.id}-{i}", "FREQTRADE_TRADE_CLOSED", payload, when,
            )
            ledger.append(ExecutionLedgerEvent(
                id=uuid.uuid4(),
                event_time=when,
                event_type="FREQTRADE_TRADE_CLOSED",
                source_system="freqtrade",
                source_event_id=f"{prefix}-{ft_run.id}-{i}",
                event_hash=event_hash,
                strategy_run_id=run.id,
                freqtrade_run_id=ft_run.id,
                normalized_payload=payload,
            ))
        session.commit()

    @staticmethod
    def _client(equity_payload):
        client = MagicMock()
        client.get_balance = AsyncMock(return_value=equity_payload)
        return client

    @pytest.mark.asyncio
    async def test_publishes_realized_pnl_equity_and_consecutive_losses(self, session: Session):
        from app.services.account_risk_firewall import AccountRiskFirewall

        run, ft_run = self._make_run(session, api_base_url="http://localhost:8080")
        self._add_closed(session, run, ft_run, [-100.0, -50.0, 200.0, -25.0])

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        await loop._publish_account_risk_state(
            session, ft_run, self._client({"total": 10_000.0}), ft_run.api_base_url,
        )

        state = await AccountRiskFirewall().check("default")
        assert state.daily_pnl == 25.0
        assert state.weekly_pnl == 25.0
        assert state.consecutive_losses == 1  # newest trade is a loss, the one before is a win
        assert state.equity == 10_000.0
        assert state.allowed is True
        assert state.reason_code == "account_risk_allowed"

    @pytest.mark.asyncio
    async def test_fraction_of_equity_loss_blocks_entries(self, session: Session):
        from app.services.account_risk_firewall import AccountRiskFirewall

        run, ft_run = self._make_run(session, api_base_url="http://localhost:8080")
        self._add_closed(session, run, ft_run, [-100.0])

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        await loop._publish_account_risk_state(
            session, ft_run, self._client({"total": 1_000.0}), ft_run.api_base_url,
        )

        state = await AccountRiskFirewall().check("default")
        # -100 on 1,000 equity = 10% >= the 3% daily limit (an absolute-currency
        # comparison against the raw -100 would have missed this).
        assert state.allowed is False
        assert state.reason_code == "daily_loss_limit_reached"

    @pytest.mark.asyncio
    async def test_equity_unavailable_still_publishes_and_blocks(self, session: Session):
        """A publisher that cannot read equity must not fall silent.

        Silence is indistinguishable from an account nothing has ever measured, which
        the firewall allows (D24). Publishing the realized figures with a null equity
        proves this publisher exists, so entries stay refused until the budget can be
        sized against an equity again.
        """
        from app.services.account_risk_firewall import AccountRiskFirewall

        run, ft_run = self._make_run(session, api_base_url="http://localhost:8080")
        self._add_closed(session, run, ft_run, [-100.0])

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        await loop._publish_account_risk_state(
            session, ft_run, self._client({"error": "unreachable"}), ft_run.api_base_url,
        )

        state = await AccountRiskFirewall().check("default")
        assert state.allowed is False
        assert state.reason_code == "account_equity_unavailable"
        # The realized figures are real measurements; only the equity is missing.
        assert state.daily_pnl == -100.0
        assert state.equity is None

    @pytest.mark.asyncio
    async def test_only_same_account_trades_are_summed(self, session: Session):
        from app.models.tenant import Tenant
        from app.services.account_risk_firewall import AccountRiskFirewall

        tenant = Tenant(slug=f"sync-{uuid.uuid4().hex[:10]}", name="sync")
        session.add(tenant)
        session.flush()

        run_a, ft_a = self._make_run(
            session, api_base_url="http://localhost:8080", tenant_id=tenant.id,
        )
        run_b, ft_b = self._make_run(
            session, api_base_url="http://localhost:8081", tenant_id=tenant.id,
        )
        self._add_closed(session, run_a, ft_a, [-100.0], prefix="a")
        self._add_closed(session, run_b, ft_b, [-9_000.0], prefix="b")

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        await loop._publish_account_risk_state(
            session, ft_a, self._client({"total": 10_000.0}), ft_a.api_base_url,
        )

        state = await AccountRiskFirewall().check("default", tenant_id=tenant.id)
        assert state.daily_pnl == -100.0  # the other account's -9,000 is not mixed in
        assert state.allowed is True

    @pytest.mark.asyncio
    async def test_one_trade_synced_by_two_runs_is_counted_once(self, session: Session):
        """Every active run syncs the same container, so one closed trade reaches the
        ledger once per run. Summing the copies would double the account's realized loss."""
        from app.models.tenant import Tenant
        from app.services.account_risk_firewall import AccountRiskFirewall

        tenant = Tenant(slug=f"dup-{uuid.uuid4().hex[:10]}", name="dup")
        session.add(tenant)
        session.flush()

        run_a, ft_a = self._make_run(
            session, api_base_url="http://localhost:8080", tenant_id=tenant.id,
        )
        run_b, ft_b = self._make_run(
            session, api_base_url="http://localhost:8080", tenant_id=tenant.id,
        )

        ledger = LedgerRepository(session)
        when = _utcnow()
        payload = {"profit_abs": -100.0, "trade_id": "shared-1"}
        for run, ft_run, tag in ((run_a, ft_a, "a"), (run_b, ft_b, "b")):
            source_event_id = f"{tag}-{ft_run.id}"
            ledger.append(ExecutionLedgerEvent(
                id=uuid.uuid4(),
                event_time=when,
                event_type="FREQTRADE_TRADE_CLOSED",
                source_system="freqtrade",
                source_event_id=source_event_id,
                event_hash=LedgerRepository.compute_event_hash(
                    "freqtrade", source_event_id, "FREQTRADE_TRADE_CLOSED", payload, when,
                ),
                strategy_run_id=run.id,
                freqtrade_run_id=ft_run.id,
                normalized_payload=payload,
            ))
        session.commit()

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        await loop._publish_account_risk_state(
            session, ft_a, self._client({"total": 10_000.0}), ft_a.api_base_url,
        )

        state = await AccountRiskFirewall().check("default", tenant_id=tenant.id)
        assert state.daily_pnl == -100.0

    @pytest.mark.asyncio
    async def test_unreadable_profit_is_skipped_not_counted_as_zero(self, session: Session):
        from app.services.account_risk_firewall import AccountRiskFirewall

        run, ft_run = self._make_run(session, api_base_url="http://localhost:8080")
        # A non-numeric profit must not silently become a 0.0 (which would break
        # the consecutive-loss streak as if it were a win).
        self._add_closed(session, run, ft_run, [-10.0, "abc", -20.0])

        loop = TradeSyncLoop(heartbeat_stale_s=30)
        await loop._publish_account_risk_state(
            session, ft_run, self._client({"total": 10_000.0}), ft_run.api_base_url,
        )

        state = await AccountRiskFirewall().check("default")
        assert state.daily_pnl == -30.0
        assert state.consecutive_losses == 2
