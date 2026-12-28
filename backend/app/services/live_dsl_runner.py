"""LiveDSLStrategyRunner — unified multi-asset automated strategy execution engine.

Evaluates active `StrategyDeployment` rows on live bar closes via SharedMarketDataBus
and routes orders directly through PaperBrokerService or BrokerExecutionService
(OKX, Alpaca, Futu, LongPort, QMT) without requiring Freqtrade.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.v3_execution import StrategyDeployment
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.broker_execution_service import BrokerExecutionService
from app.services.dsl_interpreter import compute_all_indicators, evaluate_filters, evaluate_group
from app.services.market_data_bus import market_data_bus
from app.services.position_sizer import compute_position_size
from app.services.providers.categories.cex.paper import PaperBrokerService
from app.services.risk_rules_service import RiskRulesService

logger = logging.getLogger(__name__)


class LiveDSLStrategyRunner:
    """Evaluates a StrategyDeployment against live OHLCV candles and executes signals."""

    def __init__(self) -> None:
        self._broker = BrokerExecutionService()
        self._paper = PaperBrokerService()

    async def evaluate_deployment(
        self,
        db: Session,
        deployment: StrategyDeployment,
        *,
        dry_evaluate: bool = False,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        dsl = deployment.dsl_snapshot or {}
        symbols = [str(s).strip().upper() for s in (deployment.symbols or dsl.get("symbols") or []) if str(s).strip()]
        if not symbols:
            deployment.last_evaluated_at = now
            deployment.last_error = "No target symbols configured"
            db.flush()
            return {"deployment_id": deployment.id, "status": "skipped", "reason": "no_symbols"}

        # 1. Pre-trade global risk check (for live & broker_demo modes)
        if deployment.execution_mode != "paper":
            fw_state = await AccountRiskFirewall().check("default", tenant_id=deployment.tenant_id)
            if not fw_state.allowed:
                deployment.last_evaluated_at = now
                deployment.last_error = f"Risk firewall blocked: {fw_state.reason_code}"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": fw_state.reason_code}
            rules = RiskRulesService().get_effective(db, tenant_id=deployment.tenant_id)
            if rules.kill_switch_active:
                deployment.last_evaluated_at = now
                deployment.last_error = "Kill switch active"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": "kill_switch_active"}

        entry_group = dsl.get("entry") or dsl.get("entry_logic") or {}
        exit_group = dsl.get("exit") or dsl.get("exit_logic") or {}
        filters = dsl.get("filters") or []

        actions: list[dict[str, Any]] = []
        last_sig_label = "hold"

        for sym in symbols[: max(1, int(deployment.max_open_positions or 3) * 2)]:
            candles = await market_data_bus.get_candles(sym, deployment.timeframe or "1h", limit=120, ttl_s=20.0)
            if len(candles) < 30:
                continue
            df = pd.DataFrame(candles)
            try:
                cache = compute_all_indicators(df, dsl)
                entry_mask = evaluate_group(df, entry_group, cache) & evaluate_filters(df, filters, cache)
                exit_mask = evaluate_group(df, exit_group, cache)
                entry_now = bool(entry_mask.iloc[-1]) if len(entry_mask) else False
                exit_now = bool(exit_mask.iloc[-1]) if len(exit_mask) else False
                last_close = float(df["close"].iloc[-1])
            except Exception as exc:
                logger.warning("LiveDSLRunner eval error on deployment=%s sym=%s: %s", deployment.id, sym, exc)
                deployment.last_error = str(exc)[:240]
                continue

            if not entry_now and not exit_now:
                continue

            if exit_now:
                last_sig_label = f"exit:{sym}"
                if dry_evaluate:
                    actions.append({"symbol": sym, "action": "exit", "price": last_close, "executed": False})
                    continue
                try:
                    res = await self._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side="sell",
                        qty=1.0,
                        price=last_close,
                        stop_loss=None,
                        take_profit=None,
                        reduce_only=True,
                    )
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    actions.append({"symbol": sym, "action": "exit", "price": last_close, "executed": True, "order": res})
                except Exception as exc:
                    actions.append({"symbol": sym, "action": "exit", "executed": False, "error": str(exc)[:180]})
            elif entry_now:
                last_sig_label = f"entry:{sym}"
                sl_pct = max(0.5, float(deployment.stop_loss_pct or 3.0)) / 100.0
                tp_pct = max(1.0, float(deployment.take_profit_pct or 6.0)) / 100.0
                sl_px = round(last_close * (1.0 - sl_pct), 6)
                tp_px = round(last_close * (1.0 + tp_pct), 6)
                size_res = compute_position_size(
                    symbol=sym,
                    side="buy",
                    entry_price=last_close,
                    stop_loss=sl_px,
                    take_profit=tp_px,
                    account_equity=max(100.0, float(deployment.capital_budget or 10000.0)),
                    risk_pct=max(0.1, min(float(deployment.risk_per_trade_pct or 1.0), 10.0)),
                )
                if size_res.recommended_qty <= 0:
                    actions.append({"symbol": sym, "action": "entry_skipped_zero_qty", "price": last_close})
                    continue
                if dry_evaluate:
                    actions.append(
                        {
                            "symbol": sym,
                            "action": "entry",
                            "price": last_close,
                            "qty": size_res.recommended_qty,
                            "stop_loss": sl_px,
                            "take_profit": tp_px,
                            "executed": False,
                        }
                    )
                    continue
                try:
                    res = await self._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side="buy",
                        qty=size_res.recommended_qty,
                        price=last_close,
                        stop_loss=sl_px,
                        take_profit=tp_px,
                        reduce_only=False,
                    )
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    actions.append({"symbol": sym, "action": "entry", "price": last_close, "qty": size_res.recommended_qty, "executed": True, "order": res})
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "entry", "executed": False, "error": str(exc)[:180]})

        deployment.last_evaluated_at = now
        deployment.last_signal = last_sig_label
        if actions and all(a.get("executed", True) for a in actions):
            deployment.last_error = None
        db.flush()
        return {
            "deployment_id": deployment.id,
            "name": deployment.name,
            "status": "evaluated",
            "signal": last_sig_label,
            "actions": actions,
            "evaluated_at": now.isoformat(),
        }

    async def _execute_order(
        self,
        db: Session,
        *,
        deployment: StrategyDeployment,
        symbol: str,
        side: str,
        qty: float,
        price: float,
        stop_loss: float | None,
        take_profit: float | None,
        reduce_only: bool,
    ) -> dict[str, Any]:
        if deployment.broker_provider == "paper" or deployment.execution_mode == "paper":
            return await self._paper.place_paper_order(
                db,
                tenant_id=deployment.tenant_id,
                symbol=symbol,
                side=side,
                qty=qty,
                limit_price=price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                source_type=f"deployment:{deployment.id}",
                reduce_only=reduce_only,
            )
        return await self._broker.place_order(
            db,
            tenant_id=deployment.tenant_id,
            symbol=symbol,
            side=side,
            qty=qty,
            order_type="market",
            provider_name=deployment.broker_provider,
            reduce_only=reduce_only,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )

    async def run_cycle(self) -> int:
        db = SessionLocal()
        try:
            active = (
                db.query(StrategyDeployment)
                .filter(
                    StrategyDeployment.status == "active",
                    (StrategyDeployment.engine_driver == "native_oms") | (StrategyDeployment.engine_driver.is_(None)),
                )
                .order_by(StrategyDeployment.id.asc())
                .limit(50)
                .all()
            )
            processed = 0
            for dep in active:
                try:
                    await self.evaluate_deployment(db, dep, dry_evaluate=False)
                    processed += 1
                except Exception as exc:
                    logger.warning("Deployment %s cycle error: %s", dep.id, exc)
            db.commit()
            return processed
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


class LiveDSLRunnerScheduler:
    """Periodic background scheduler for managed multi-asset DSL deployments."""

    def __init__(self, interval_s: float = 60.0) -> None:
        self._interval_s = max(15.0, float(interval_s))
        self._runner = LiveDSLStrategyRunner()
        self._task: asyncio.Task | None = None

    async def _loop(self) -> None:
        while True:
            try:
                await self._runner.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("LiveDSLRunnerScheduler cycle failed: %s", exc)
            await asyncio.sleep(self._interval_s)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
