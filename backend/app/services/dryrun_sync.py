"""DryRunSyncService — sync Freqtrade dry-run trades into Execution Ledger."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ledger import ExecutionLedgerEvent
from app.repositories.ledger_repository import LedgerRepository
from app.services.freqtrade_client import FreqtradeClient

logger = logging.getLogger(__name__)


def _tenant_for_run(db: Session, strategy_run_id: uuid.UUID) -> int | None:
    from app.domain.execution import StrategyRun
    from app.domain.strategy import StrategyVersion

    return db.scalar(
        select(StrategyVersion.tenant_id)
        .select_from(StrategyRun)
        .join(StrategyVersion, StrategyVersion.id == StrategyRun.strategy_version_id)
        .where(StrategyRun.id == strategy_run_id)
    )


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _venue_event_time(event_type: str, trade_data: dict[str, Any]) -> datetime | None:
    """The venue's own timestamp for the event, or None when it carries none.

    Sync time says when this process looked, not when the trade happened; daily and
    weekly loss windows must be measured against the venue's clock.
    """
    raw = trade_data.get(
        "close_date" if event_type == "FREQTRADE_TRADE_CLOSED" else "open_date"
    )
    if isinstance(raw, datetime):
        parsed = raw
    elif isinstance(raw, str) and raw:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


class SyncResult:
    def __init__(self) -> None:
        self.new_events: int = 0
        self.open_trades: int = 0
        self.closed_trades: int = 0
        self.errors: list[str] = []

    @property
    def success(self) -> bool:
        return len(self.errors) == 0


class DryRunSyncService:
    def __init__(self, session: Session, api_url: str | None = None):
        self._session = session
        self._ledger = LedgerRepository(session)
        self._client = FreqtradeClient(base_url=api_url)

    async def sync_trades(
        self,
        dryrun_run_id: int | uuid.UUID,
        correlation_id: uuid.UUID | None = None,
        *,
        strategy_run_id: uuid.UUID | None = None,
        freqtrade_run_id: uuid.UUID | None = None,
    ) -> SyncResult:
        """Sync the venue's trades into the ledger.

        ``strategy_run_id`` / ``freqtrade_run_id`` name the run these trades belong to.
        Without them the events are unreadable by the materializer, the loss windows and
        the circuit breaker, which all select on those columns.
        """
        result = SyncResult()

        status_data = await self._client.get_status()
        if not FreqtradeClient.is_success(status_data):
            result.errors.append(f"failed to get status: {status_data.get('error')}")
            return result

        if isinstance(status_data, list):
            open_trades = status_data
        else:
            open_trades = status_data.get("result", []) if isinstance(status_data, dict) else []

        result.open_trades = len(open_trades)

        for trade in open_trades:
            trade_id = trade.get("trade_id") or trade.get("id")
            if trade_id is None:
                continue
            source_event_id = f"dryrun-{dryrun_run_id}-trade-{trade_id}"
            is_open = trade.get("is_open", True)

            if is_open:
                event_type = "FREQTRADE_TRADE_OPENED"
            else:
                event_type = "FREQTRADE_TRADE_CLOSED"
                result.closed_trades += 1

            created = self._write_trade_event(
                event_type=event_type,
                source_event_id=source_event_id,
                trade_data=trade,
                dryrun_run_id=dryrun_run_id,
                correlation_id=correlation_id,
                strategy_run_id=strategy_run_id,
                freqtrade_run_id=freqtrade_run_id,
            )
            if created:
                result.new_events += 1

        trades_data = await self._client.get_trades()
        if FreqtradeClient.is_success(trades_data):
            closed_trades = trades_data.get("trades", [])
            if isinstance(closed_trades, list):
                for trade in closed_trades:
                    trade_id = trade.get("trade_id") or trade.get("id")
                    if trade_id is None:
                        continue
                    if not trade.get("is_open", True):
                        source_event_id = f"dryrun-{dryrun_run_id}-closed-{trade_id}"
                        created = self._write_trade_event(
                            event_type="FREQTRADE_TRADE_CLOSED",
                            source_event_id=source_event_id,
                            trade_data=trade,
                            dryrun_run_id=dryrun_run_id,
                            correlation_id=correlation_id,
                            strategy_run_id=strategy_run_id,
                            freqtrade_run_id=freqtrade_run_id,
                        )
                        if created:
                            result.new_events += 1
                            result.closed_trades += 1

        return result

    def _event_exists(
        self,
        source_event_id: str,
        event_type: str,
        *,
        strategy_run_id: uuid.UUID | None = None,
        freqtrade_run_id: uuid.UUID | None = None,
    ) -> bool:
        """Whether this venue event is already in the ledger, whatever time it carries.

        ``LedgerRepository.append`` only dedups within one ``event_time``, so re-stamping
        an already-synced trade with its venue time would append a second copy and
        double-count its PnL.

        An event written before the run correlation existed cannot be read by the
        materializer, the loss windows or the circuit breaker. The ``source_event_id`` this
        call was built from already names this run, so the missing correlation is filled in
        here; the event's own facts and hash are untouched.
        """
        stmt = select(ExecutionLedgerEvent).where(
            ExecutionLedgerEvent.source_system == "freqtrade",
            ExecutionLedgerEvent.source_event_id == source_event_id,
            ExecutionLedgerEvent.event_type == event_type,
        ).limit(1)
        existing = self._session.scalar(stmt)
        if existing is None:
            return False
        if strategy_run_id is not None and existing.strategy_run_id is None:
            existing.strategy_run_id = strategy_run_id
            existing.freqtrade_run_id = freqtrade_run_id
            existing.tenant_id = _tenant_for_run(self._session, strategy_run_id)
            logger.info(
                "Correlated orphaned %s event %s with strategy run %s",
                event_type, source_event_id, strategy_run_id,
            )
        return True

    def _write_trade_event(
        self,
        event_type: str,
        source_event_id: str,
        trade_data: dict[str, Any],
        dryrun_run_id: int | uuid.UUID,
        correlation_id: uuid.UUID | None = None,
        *,
        strategy_run_id: uuid.UUID | None = None,
        freqtrade_run_id: uuid.UUID | None = None,
    ) -> bool:
        if self._event_exists(
            source_event_id, event_type,
            strategy_run_id=strategy_run_id, freqtrade_run_id=freqtrade_run_id,
        ):
            return False

        now = _utcnow()
        event_time = _venue_event_time(event_type, trade_data) or now
        payload = {
            # str(): the loop identifies the run by FreqtradeRun.id, a UUID, and this
            # column is JSONB — a bare UUID made every insert raise TypeError.
            "dryrun_run_id": str(dryrun_run_id),
            "trade_id": trade_data.get("trade_id") or trade_data.get("id"),
            "pair": trade_data.get("pair"),
            "is_open": trade_data.get("is_open"),
            "open_rate": trade_data.get("open_rate"),
            "close_rate": trade_data.get("close_rate"),
            "profit_ratio": trade_data.get("profit_ratio"),
            "profit_abs": trade_data.get("profit_abs"),
            "stake_amount": trade_data.get("stake_amount"),
            "amount": trade_data.get("amount"),
            # Futures trades carry the direction; a payload without it leaves the side unknown.
            "is_short": trade_data.get("is_short"),
            "open_date": trade_data.get("open_date"),
            "close_date": trade_data.get("close_date"),
            "stoploss_current_dist_ratio": trade_data.get("stoploss_current_dist_ratio"),
        }
        event_hash = LedgerRepository.compute_event_hash(
            "freqtrade", source_event_id, event_type, payload, event_time,
        )
        evt = ExecutionLedgerEvent(
            id=uuid.uuid4(),
            event_time=event_time,
            event_type=event_type,
            source_system="freqtrade",
            source_event_id=source_event_id,
            event_hash=event_hash,
            symbol=trade_data.get("pair"),
            correlation_id=correlation_id,
            strategy_run_id=strategy_run_id,
            freqtrade_run_id=freqtrade_run_id,
            normalized_payload=payload,
        )
        _, created = self._ledger.append(evt)
        return created
