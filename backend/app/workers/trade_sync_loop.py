"""TradeSyncLoop — periodically syncs Freqtrade trades into Execution Ledger."""
from __future__ import annotations

import asyncio
import logging
import math
import uuid
from datetime import datetime, timezone, timedelta

from sqlalchemy import select, and_
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database import WorkerSessionLocal
from app.domain.execution import StrategyRun, FreqtradeRun
from app.domain.ledger import ExecutionLedgerEvent
from app.domain.risk import CapitalPool
from app.repositories.ledger_repository import LedgerRepository
from app.services.command_bus import CommandBusService
from app.services.dryrun_sync import DryRunSyncService
from app.services.freqtrade_client import FreqtradeClient
from app.services.live_small.circuit_breaker import check_circuit_breaker, TradeResult

logger = logging.getLogger(__name__)


def _naive(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=None) if value is not None and value.tzinfo else value


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _newest_per_trade(events: list[ExecutionLedgerEvent]) -> list[ExecutionLedgerEvent]:
    """One event per venue trade, newest by event time, first-seen order preserved.

    Every active FreqtradeRun syncs the same container, so one closed trade reaches the
    ledger once per run. Summing them all would multiply the account's realized loss.
    """
    slots: dict[str, int] = {}
    kept: list[ExecutionLedgerEvent] = []
    for evt in events:
        payload = evt.normalized_payload or {}
        key = str(payload.get("trade_id") or evt.source_event_id or evt.id)
        pos = slots.get(key)
        if pos is None:
            slots[key] = len(kept)
            kept.append(evt)
            continue
        if _naive(evt.event_time) >= _naive(kept[pos].event_time):
            kept[pos] = evt
    return kept


class TradeSyncLoop:
    def __init__(
        self,
        session_factory: sessionmaker | None = None,
        sync_interval_s: float | None = None,
        heartbeat_stale_s: int | None = None,
        enabled: bool | None = None,
    ) -> None:
        self._session_factory = session_factory or WorkerSessionLocal
        self._sync_interval = sync_interval_s if sync_interval_s is not None else settings.trade_sync_interval_s
        self._heartbeat_stale_s = heartbeat_stale_s if heartbeat_stale_s is not None else settings.trade_sync_heartbeat_stale_s
        self._enabled = enabled if enabled is not None else settings.trade_sync_enabled
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        if not self._enabled:
            logger.info("Trade sync loop disabled")
            return
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="trade-sync-loop")
        logger.info(
            "Trade sync loop started (interval=%.1fs, heartbeat_stale=%ds)",
            self._sync_interval, self._heartbeat_stale_s,
        )

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stop.set()
        try:
            await asyncio.wait_for(self._task, timeout=10.0)
        except asyncio.TimeoutError:
            self._task.cancel()
        self._task = None
        logger.info("Trade sync loop stopped")

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._sync_interval)
                return
            except asyncio.TimeoutError:
                pass
            await self._tick()

    async def _tick(self) -> None:
        db = self._session_factory()
        try:
            active_runs = self._get_active_runs(db)
            for ft_run in active_runs:
                await self._sync_single_run(db, ft_run)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Trade sync tick failed")
        finally:
            db.close()

    def _get_active_runs(self, db: Session) -> list[FreqtradeRun]:
        stmt = select(FreqtradeRun).where(
            FreqtradeRun.status.in_(["running", "degraded"])
        )
        return list(db.scalars(stmt).all())

    async def _sync_single_run(self, db: Session, ft_run: FreqtradeRun) -> None:
        api_url = ft_run.api_base_url or settings.freqtrade_url
        client = FreqtradeClient(base_url=api_url)

        # 1. Heartbeat check
        ping_result = await client.ping()
        alive = FreqtradeClient.is_success(ping_result)

        if alive:
            ft_run.last_heartbeat_at = _utcnow()
            if ft_run.status == "degraded":
                ft_run.status = "running"
                logger.info("FreqtradeRun %s recovered from degraded", ft_run.id)
        else:
            self._handle_heartbeat_failure(db, ft_run)
            return

        # 2. Sync trades into Ledger
        sync_svc = DryRunSyncService(db, api_url=api_url)
        correlation_id = uuid.uuid5(uuid.NAMESPACE_DNS, f"sync-{ft_run.id}")
        try:
            result = await sync_svc.sync_trades(
                dryrun_run_id=ft_run.id,
                correlation_id=correlation_id,
                strategy_run_id=ft_run.strategy_run_id,
                freqtrade_run_id=ft_run.id,
            )
            if result.new_events > 0:
                await self._broadcast_trade_update(ft_run, result)
                logger.debug(
                    "Synced %d new events for FreqtradeRun %s",
                    result.new_events, ft_run.id,
                )
        except Exception:
            logger.exception("Trade sync failed for FreqtradeRun %s", ft_run.id)

        # 2b. Materialize orders/trades/positions from Ledger events
        try:
            from app.services.order_materializer import OrderMaterializerService
            mat_svc = OrderMaterializerService(db)
            mat_svc.materialize_for_run(ft_run.strategy_run_id)
        except Exception:
            logger.debug("Order materialization skipped for run %s", ft_run.strategy_run_id)

        # 3. Circuit breaker check
        self._check_circuit_breaker(db, ft_run)

        # 3b. Publish realized PnL + equity into the account risk firewall
        await self._publish_account_risk_state(db, ft_run, client, api_url)

        # 4. Strategy promotion check
        try:
            from app.services.strategy_promotion_service import StrategyPromotionService
            promo_svc = StrategyPromotionService(db)
            promo_svc.promote_if_eligible(ft_run.strategy_run_id)
        except Exception:
            logger.debug("Promotion check skipped for run %s", ft_run.strategy_run_id)

    @staticmethod
    def _profit_abs(payload: dict | None) -> float | None:
        """Realized PnL of one closed trade in account currency (None when unusable)."""
        raw = (payload or {}).get("profit_abs")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return None
        value = float(raw)
        return value if math.isfinite(value) else None

    @staticmethod
    def _equity_from_balance(balance: object) -> float | None:
        """Account equity (stake currency) from the freqtrade /balance payload."""
        if not isinstance(balance, dict) or balance.get("error"):
            return None
        for key in ("total", "value", "capital"):
            raw = balance.get(key)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                continue
            value = float(raw)
            if math.isfinite(value) and value > 0:
                return value
        return None

    async def _publish_account_risk_state(
        self, db: Session, ft_run: FreqtradeRun, client, api_url: str,
    ) -> None:
        """Publish realized daily/weekly PnL + equity into the account risk firewall.

        The firewall's loss limits are fractions of account equity, so both an
        absolute realized PnL and the equity it is measured against are required.
        Only trades of the same freqtrade account (``api_base_url``) are summed,
        so the PnL and the equity always describe the same account.

        When equity cannot be read the realized figures are still published with a
        null equity. Silence would be indistinguishable from an account nothing has
        ever measured, which the firewall allows; a record proving this publisher
        exists makes it refuse entries until the budget can be sized again.
        """
        from app.services.account_risk_firewall import AccountRiskFirewall

        try:
            balance = await client.get_balance()
            equity = self._equity_from_balance(balance)
            if equity is None:
                logger.warning(
                    "Account equity unavailable for FreqtradeRun %s; publishing realized "
                    "figures without it so the firewall refuses entries",
                    ft_run.id,
                )

            strategy_run = db.get(StrategyRun, ft_run.strategy_run_id)
            tenant_id = ft_run.tenant_id
            if tenant_id is None and strategy_run is not None:
                tenant_id = strategy_run.tenant_id

            now = _utcnow()
            day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            week_start = day_start - timedelta(days=day_start.weekday())

            stmt = (
                select(ExecutionLedgerEvent)
                .join(FreqtradeRun, FreqtradeRun.id == ExecutionLedgerEvent.freqtrade_run_id)
                .where(and_(
                    ExecutionLedgerEvent.event_type == "FREQTRADE_TRADE_CLOSED",
                    ExecutionLedgerEvent.event_time >= week_start,
                    FreqtradeRun.api_base_url == api_url,
                ))
            )
            if tenant_id is not None:
                stmt = stmt.where(FreqtradeRun.tenant_id == tenant_id)
            else:
                stmt = stmt.where(FreqtradeRun.id == ft_run.id)

            events = list(db.scalars(stmt).all())
            events = _newest_per_trade(events)

            daily_pnl = 0.0
            weekly_pnl = 0.0
            ordered: list[tuple[datetime | None, float]] = []
            for evt in events:
                profit = self._profit_abs(evt.normalized_payload)
                if profit is None:
                    # An unreadable PnL must not be silently counted as 0.
                    logger.warning(
                        "Skipping FREQTRADE_TRADE_CLOSED event %s with unusable profit_abs",
                        getattr(evt, "id", None),
                    )
                    continue
                ordered.append((evt.event_time, profit))
                weekly_pnl += profit
                if evt.event_time is not None and _naive(evt.event_time) >= day_start:
                    daily_pnl += profit

            ordered.sort(key=lambda item: (item[0] is None, item[0] or now))
            consecutive_losses = 0
            for _event_time, profit in reversed(ordered):
                if profit < 0:
                    consecutive_losses += 1
                else:
                    break

            await AccountRiskFirewall().publish_realized_state(
                "default",
                daily_pnl=daily_pnl,
                weekly_pnl=weekly_pnl,
                consecutive_losses=consecutive_losses,
                equity=equity,
                tenant_id=tenant_id,
            )
        except Exception:
            logger.exception("Failed to publish account risk state for FreqtradeRun %s", ft_run.id)

    def _check_circuit_breaker(self, db: Session, ft_run: FreqtradeRun) -> None:
        """Check circuit breaker conditions and submit emergency_stop if triggered."""
        strategy_run = db.get(StrategyRun, ft_run.strategy_run_id)
        if not strategy_run:
            return

        # Get today's closed trades from Ledger
        today_start = _utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = (
            select(ExecutionLedgerEvent)
            .where(and_(
                ExecutionLedgerEvent.strategy_run_id == ft_run.strategy_run_id,
                ExecutionLedgerEvent.event_type == "FREQTRADE_TRADE_CLOSED",
                ExecutionLedgerEvent.event_time >= today_start,
            ))
            # The consecutive-loss count reads the list backwards, so the order must be
            # the venue's event order, not whatever the database returns.
            .order_by(ExecutionLedgerEvent.event_time.asc())
        )
        today_events = list(db.scalars(stmt).all())
        today_events = _newest_per_trade(today_events)

        if not today_events:
            return

        # Convert to TradeResult
        trades_today = []
        for evt in today_events:
            payload = evt.normalized_payload or {}
            profit_abs = float(payload.get("profit_abs") or 0)
            profit_pct = float(payload.get("profit_ratio") or 0)
            trades_today.append(TradeResult(
                profit_abs=profit_abs,
                profit_pct=profit_pct,
                is_win=profit_abs > 0,
            ))

        # The capital pool owns both the budget and the daily loss limit; nothing is
        # invented for a run whose pool is missing or unusable.
        pool = (
            db.get(CapitalPool, strategy_run.capital_pool_id)
            if strategy_run.capital_pool_id
            else None
        )
        total_budget = float(pool.total_budget or 0.0) if pool is not None else 0.0
        max_daily_loss_pct = float(pool.max_daily_loss_pct or 0.0) if pool is not None else 0.0

        if total_budget > 0 and max_daily_loss_pct > 0:
            cb_result = check_circuit_breaker(
                trades_today, total_budget, max_daily_loss_pct=max_daily_loss_pct,
            )
        else:
            # Without a budget the loss share of equity is unmeasurable, so only the
            # budget-independent consecutive-loss breaker can trip.
            logger.warning(
                "Circuit breaker for FreqtradeRun %s has no usable capital pool budget or "
                "daily loss limit; evaluating consecutive losses only",
                ft_run.id,
            )
            cb_result = check_circuit_breaker(trades_today, 0.0)
            cb_result["daily_loss_pct"] = None

        if cb_result["should_stop"]:
            logger.warning(
                "Circuit breaker TRIGGERED for FreqtradeRun %s: %s",
                ft_run.id, cb_result["reasons"],
            )
            self._submit_emergency_stop(db, ft_run, cb_result)

    def _submit_emergency_stop(self, db: Session, ft_run: FreqtradeRun, cb_result: dict) -> None:
        """Submit an emergency_stop command via Command Bus."""
        cmd_svc = CommandBusService(db)
        idemp_key = f"circuit-breaker-{ft_run.id}-{_utcnow().strftime('%Y%m%d')}"

        cmd, created = cmd_svc.enqueue(
            command_type="emergency_stop",
            aggregate_type="strategy_run",
            aggregate_id=ft_run.strategy_run_id,
            payload={
                "freqtrade_run_id": str(ft_run.id),
                "strategy_run_id": str(ft_run.strategy_run_id),
                "trigger": "circuit_breaker",
                "reasons": cb_result["reasons"],
                "daily_loss_pct": cb_result["daily_loss_pct"],
                "consecutive_losses": cb_result["consecutive_losses"],
            },
            requested_by="trade_sync_loop:circuit_breaker",
            idempotency_key=idemp_key,
        )

        if created:
            logger.warning(
                "Emergency stop command submitted for FreqtradeRun %s (cmd=%s)",
                ft_run.id, cmd.id,
            )
            # Write circuit breaker event to ledger
            ledger = LedgerRepository(db)
            now = _utcnow()
            payload = {
                "freqtrade_run_id": str(ft_run.id),
                "reasons": cb_result["reasons"],
                "daily_loss_pct": cb_result["daily_loss_pct"],
                "consecutive_losses": cb_result["consecutive_losses"],
            }
            event_hash = LedgerRepository.compute_event_hash(
                "alphaloop", idemp_key, "CIRCUIT_BREAKER_TRIPPED", payload, now,
            )
            evt = ExecutionLedgerEvent(
                id=uuid.uuid4(),
                event_time=now,
                event_type="CIRCUIT_BREAKER_TRIPPED",
                source_system="alphaloop",
                source_event_id=idemp_key,
                event_hash=event_hash,
                strategy_run_id=ft_run.strategy_run_id,
                freqtrade_run_id=ft_run.id,
                normalized_payload=payload,
            )
            ledger.append(evt)
        else:
            logger.debug("Circuit breaker stop already submitted today for %s", ft_run.id)

    def _handle_heartbeat_failure(self, db: Session, ft_run: FreqtradeRun) -> None:
        if ft_run.last_heartbeat_at:
            elapsed = (_utcnow() - _naive(ft_run.last_heartbeat_at)).total_seconds()
        else:
            elapsed = float("inf")

        if elapsed > self._heartbeat_stale_s and ft_run.status != "degraded":
            ft_run.status = "degraded"
            self._write_degraded_event(db, ft_run)
            logger.warning("FreqtradeRun %s degraded (no heartbeat for %.0fs)", ft_run.id, elapsed)
            # Ids are read here, while the session is open: the task runs after the tick closes it
            # and a detached instance would raise and silently drop the alert.
            asyncio.get_event_loop().create_task(self._broadcast_alert(
                freqtrade_run_id=str(ft_run.id),
                strategy_run_id=str(ft_run.strategy_run_id),
                tenant_id=ft_run.tenant_id,
                alert_type="degraded",
                message=(
                    f"No heartbeat for {int(elapsed)}s"
                    if math.isfinite(elapsed)
                    else "No heartbeat ever received"
                ),
            ))

    def _write_degraded_event(self, db: Session, ft_run: FreqtradeRun) -> None:
        ledger = LedgerRepository(db)
        now = _utcnow()
        payload = {
            "freqtrade_run_id": str(ft_run.id),
            "reason": "heartbeat_timeout",
            "stale_threshold_s": self._heartbeat_stale_s,
        }
        event_hash = LedgerRepository.compute_event_hash(
            "alphaloop", f"degraded-{ft_run.id}", "FREQTRADE_RUN_DEGRADED", payload, now,
        )
        evt = ExecutionLedgerEvent(
            id=uuid.uuid4(),
            event_time=now,
            event_type="FREQTRADE_RUN_DEGRADED",
            source_system="alphaloop",
            source_event_id=f"degraded-{ft_run.id}",
            event_hash=event_hash,
            strategy_run_id=ft_run.strategy_run_id,
            freqtrade_run_id=ft_run.id,
            normalized_payload=payload,
        )
        ledger.append(evt)

    async def _broadcast_trade_update(self, ft_run: FreqtradeRun, sync_result) -> None:
        """Broadcast trade sync updates to WebSocket subscribers."""
        try:
            from app.routers.websocket import manager
            # A run without a tenant is a platform-wide run; a tenant run must never reach
            # another tenant's sockets (broadcast() fans out to every connection when
            # tenant_id is None).
            await manager.broadcast("trades", {
                "freqtrade_run_id": str(ft_run.id),
                "strategy_run_id": str(ft_run.strategy_run_id),
                "new_events": sync_result.new_events,
                "open_trades": sync_result.open_trades,
                "closed_trades": sync_result.closed_trades,
                "timestamp": _utcnow().isoformat(),
            }, tenant_id=ft_run.tenant_id)
        except Exception:
            pass  # Non-critical — don't break sync loop

    async def _broadcast_alert(
        self,
        *,
        freqtrade_run_id: str,
        strategy_run_id: str,
        tenant_id: int | None,
        alert_type: str,
        message: str,
    ) -> None:
        """Broadcast alert events to WebSocket subscribers."""
        try:
            from app.routers.websocket import manager
            await manager.broadcast("alerts", {
                "type": alert_type,
                "freqtrade_run_id": freqtrade_run_id,
                "strategy_run_id": strategy_run_id,
                "message": message,
                "timestamp": _utcnow().isoformat(),
            }, tenant_id=tenant_id)
        except Exception:
            pass
