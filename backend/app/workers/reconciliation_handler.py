"""StartReconciliationHandler — compare DB run state with actual process state."""
from __future__ import annotations

import asyncio
import logging
import uuid as uuid_mod
from typing import Any

from sqlalchemy.orm import Session

from app.domain.command import CommandBusCommand
from app.services.reconciliation_service import ReconciliationService
from app.workers.handlers import CommandHandler

logger = logging.getLogger(__name__)


def _to_uuid(val: Any) -> uuid_mod.UUID:
    return val if isinstance(val, uuid_mod.UUID) else uuid_mod.UUID(str(val))


def _fetch_exchange_positions(session: Session, *, tenant_id: int | None = None) -> list[dict]:
    """Fetch open positions from Freqtrade or fall back to tenant-scoped unified direct brokers."""
    try:
        from app.services.freqtrade_client import FreqtradeClient

        client = FreqtradeClient()
        result = asyncio.run(client.get_status())
        if isinstance(result, list) and result:
            return result
        if isinstance(result, dict) and not result.get("error"):
            res_list = result.get("result", []) if "result" in result else []
            if res_list:
                return res_list
    except Exception as exc:
        logger.debug("Freqtrade position probe skipped during reconciliation: %s", exc)

    # Strictly tenant-scoped multi-asset direct broker fallback (never scan across tenants)
    if tenant_id is None:
        return []
    try:
        from app.services.broker_execution_service import BrokerExecutionService

        ov = asyncio.run(BrokerExecutionService().get_overview(session, tenant_id=tenant_id))
        direct = []
        for p in ov.get("positions") or []:
            direct.append(
                {
                    "pair": p.get("symbol"),
                    "amount": float(p.get("qty") or 0),
                    "open_rate": float(p.get("avg_entry_price") or 0),
                    "is_short": str(p.get("side") or "long").lower() == "short",
                    "provider": p.get("provider"),
                }
            )
        return direct
    except Exception as exc:
        logger.warning("Could not fetch direct broker positions during reconciliation: %s", exc)
    return []


class StartReconciliationHandler(CommandHandler):
    def execute(self, command: CommandBusCommand, session: Session) -> dict[str, Any]:
        payload = command.payload

        raw_strategy_run_id = payload.get("strategy_run_id")
        raw_freqtrade_run_id = payload.get("freqtrade_run_id")

        if not raw_strategy_run_id or not raw_freqtrade_run_id:
            raise ValueError(
                "reconciliation requires both strategy_run_id and freqtrade_run_id in payload"
            )

        strategy_run_id = _to_uuid(raw_strategy_run_id)
        freqtrade_run_id = _to_uuid(raw_freqtrade_run_id)

        service = ReconciliationService(session)

        # Step 1: Start reconciliation (creates event + ledger entry)
        event = service.start_reconciliation(strategy_run_id, freqtrade_run_id)
        event_id = event.id

        try:
            # Resolve StrategyRun's owning tenant_id for strict multi-tenant broker isolation
            run_tenant_id: int | None = None
            try:
                from app.domain.execution import StrategyRun
                from app.domain.strategy import StrategyVersion

                srun = session.get(StrategyRun, strategy_run_id)
                if srun is not None and srun.strategy_version_id is not None:
                    sver = session.get(StrategyVersion, srun.strategy_version_id)
                    if sver is not None:
                        run_tenant_id = sver.tenant_id
            except Exception:
                run_tenant_id = None

            # Step 2: Fetch live positions from Freqtrade or tenant-scoped direct brokers
            freqtrade_positions = _fetch_exchange_positions(session, tenant_id=run_tenant_id)

            # Step 3: Execute reconciliation (compare positions, compute drift)
            drift_summary = service.execute(event_id, freqtrade_positions)

            # Step 4: Mark complete
            service.complete(event_id, success=True)

            return {
                "reconciliation_event_id": str(event_id),
                "strategy_run_id": str(strategy_run_id),
                "freqtrade_run_id": str(freqtrade_run_id),
                "drift_summary": drift_summary,
                "status": "completed",
            }
        except Exception as exc:
            logger.error("Reconciliation failed for event %s: %s", event_id, exc)
            try:
                service.complete(event_id, success=False)
            except Exception as complete_exc:
                logger.error("Failed to mark reconciliation as failed: %s", complete_exc)
            return {
                "reconciliation_event_id": str(event_id),
                "strategy_run_id": str(strategy_run_id),
                "freqtrade_run_id": str(freqtrade_run_id),
                "status": "failed",
                "error": str(exc),
            }
