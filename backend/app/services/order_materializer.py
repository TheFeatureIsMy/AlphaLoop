"""OrderMaterializerService — materializes Ledger events into execution_orders/trades/positions."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select, and_
from sqlalchemy.orm import Session

from app.domain.ledger import ExecutionLedgerEvent
from app.domain.order import ExecutionOrder, ExecutionTrade, ExecutionPosition

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _dec(val) -> Decimal | None:
    if val is None:
        return None
    return Decimal(str(val))


def _tenant_for_run(db: Session, run_id: uuid.UUID) -> int | None:
    from app.domain.execution import StrategyRun
    from app.domain.strategy import StrategyVersion

    return db.scalar(
        select(StrategyVersion.tenant_id)
        .select_from(StrategyRun)
        .join(StrategyVersion, StrategyVersion.id == StrategyRun.strategy_version_id)
        .where(StrategyRun.id == run_id)
    )


def _tenant_scope(column, tenant_id: int | None):
    return column.is_(None) if tenant_id is None else column == tenant_id


def _trade_side(payload: dict) -> str | None:
    """Freqtrade reports direction as `is_short`; a payload without it leaves the side unknown."""
    raw = payload.get("is_short")
    if raw is None:
        return None
    return "short" if bool(raw) else "long"


def _venue_time(payload: dict, key: str) -> datetime | None:
    """The venue's own timestamp for a payload field, or None when it carries none.

    A row stamped with the sync clock reports when this process looked, not when the trade
    happened, which puts a trade closed yesterday into today's review window.
    """
    raw = payload.get(key)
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


class OrderMaterializerService:
    """Processes unprocessed Ledger events and upserts materialized order/trade/position rows."""

    def __init__(self, db: Session):
        self._db = db

    def materialize_for_run(self, strategy_run_id: uuid.UUID) -> int:
        """Materialize all trade events for a given strategy run. Returns count of changes."""
        events = list(self._db.scalars(
            select(ExecutionLedgerEvent)
            .where(and_(
                ExecutionLedgerEvent.strategy_run_id == strategy_run_id,
                ExecutionLedgerEvent.event_type.in_([
                    "FREQTRADE_TRADE_OPENED",
                    "FREQTRADE_TRADE_CLOSED",
                    "FREQTRADE_ORDER_OPENED",
                    "FREQTRADE_ORDER_FILLED",
                    "FREQTRADE_ORDER_CANCELLED",
                ]),
            ))
            .order_by(ExecutionLedgerEvent.event_time.asc())
        ).all())

        tenant_id = _tenant_for_run(self._db, strategy_run_id)

        changes = 0
        for evt in events:
            if evt.event_type in ("FREQTRADE_TRADE_OPENED", "FREQTRADE_TRADE_CLOSED"):
                changes += self._materialize_trade(evt, tenant_id)
            elif evt.event_type in ("FREQTRADE_ORDER_OPENED", "FREQTRADE_ORDER_FILLED", "FREQTRADE_ORDER_CANCELLED"):
                changes += self._materialize_order(evt, tenant_id)

        if changes:
            self._db.flush()  # ensure trade status updates are visible
            self._update_positions(strategy_run_id)
            self._db.flush()

        return changes

    def _materialize_trade(self, evt: ExecutionLedgerEvent, tenant_id: int | None) -> int:
        payload = evt.normalized_payload or {}
        trade_id = str(payload.get("trade_id", ""))
        if not trade_id:
            return 0

        source_trade_id = f"ft-{trade_id}"

        # The worker session bypasses RLS, so an unscoped lookup matches another tenant's row that
        # happens to carry the same freqtrade trade id and overwrites it with this tenant's payload.
        # The unique key is (tenant_id, source_system, source_trade_id); the lookup must match it.
        existing = self._db.scalars(
            select(ExecutionTrade).where(and_(
                _tenant_scope(ExecutionTrade.tenant_id, tenant_id),
                ExecutionTrade.source_system == "freqtrade",
                ExecutionTrade.source_trade_id == source_trade_id,
            )).limit(1)
        ).first()

        now = _utcnow()
        event_time = evt.event_time or now
        is_open = payload.get("is_open", True)
        venue_open = _venue_time(payload, "open_date")
        venue_close = _venue_time(payload, "close_date")

        if existing:
            # Update
            existing.latest_ledger_event_id = evt.id
            existing.status = "open" if is_open else "closed"
            existing.close_rate = _dec(payload.get("close_rate"))
            existing.profit_abs = _dec(payload.get("profit_abs"))
            side = _trade_side(payload)
            if side is not None:
                existing.side = side
            # Despite the column name, profit_pct stores freqtrade's profit_ratio
            # (a ratio, 0.015 = +1.5%). Normalising it to percentage points needs a
            # backfill of existing rows, so consumers convert at their boundary.
            existing.profit_pct = _dec(payload.get("profit_ratio"))
            # The venue's own clock wins over whatever an earlier sync stamped, so a row
            # written before the venue time was honoured heals on the next sync.
            if venue_open is not None:
                existing.opened_at = venue_open
            if not is_open:
                existing.closed_at = venue_close or event_time
            existing.last_synced_at = now
            existing.raw_payload = payload
            return 1
        else:
            # Insert
            trade = ExecutionTrade(
                latest_ledger_event_id=evt.id,
                strategy_run_id=evt.strategy_run_id,
                freqtrade_run_id=evt.freqtrade_run_id,
                source_system="freqtrade",
                source_trade_id=source_trade_id,
                exchange="binance",
                symbol=payload.get("pair", "UNKNOWN"),
                side=_trade_side(payload),
                open_rate=_dec(payload.get("open_rate")),
                close_rate=_dec(payload.get("close_rate")),
                amount=_dec(payload.get("amount") or payload.get("stake_amount")),
                profit_abs=_dec(payload.get("profit_abs")),
                profit_pct=_dec(payload.get("profit_ratio")),
                status="open" if is_open else "closed",
                opened_at=venue_open or event_time,
                closed_at=None if is_open else (venue_close or event_time),
                last_synced_at=now,
                raw_payload=payload,
            )
            self._db.add(trade)
            self._db.flush()
            return 1

    def _materialize_order(self, evt: ExecutionLedgerEvent, tenant_id: int | None) -> int:
        payload = evt.normalized_payload or {}
        order_id = str(payload.get("order_id", payload.get("ft_order_id", "")))
        if not order_id:
            return 0

        source_order_id = f"ft-{order_id}"

        existing = self._db.scalars(
            select(ExecutionOrder).where(and_(
                _tenant_scope(ExecutionOrder.tenant_id, tenant_id),
                ExecutionOrder.source_system == "freqtrade",
                ExecutionOrder.source_order_id == source_order_id,
            )).limit(1)
        ).first()

        now = _utcnow()
        event_time = evt.event_time or now

        if evt.event_type == "FREQTRADE_ORDER_CANCELLED":
            status = "cancelled"
        elif evt.event_type == "FREQTRADE_ORDER_FILLED":
            status = "filled"
        else:
            status = "open"

        if existing:
            existing.latest_ledger_event_id = evt.id
            existing.status = status
            existing.filled_amount = _dec(payload.get("filled_amount") or payload.get("amount"))
            if status in ("filled", "cancelled"):
                existing.closed_at = event_time
            existing.last_synced_at = now
            existing.raw_payload = payload
            return 1
        else:
            order = ExecutionOrder(
                latest_ledger_event_id=evt.id,
                strategy_run_id=evt.strategy_run_id,
                freqtrade_run_id=evt.freqtrade_run_id,
                source_system="freqtrade",
                source_order_id=source_order_id,
                freqtrade_trade_id=str(payload.get("trade_id", "")),
                exchange="binance",
                symbol=payload.get("pair", payload.get("symbol", "UNKNOWN")),
                side=payload.get("side", "buy"),
                order_type=payload.get("order_type", "market"),
                price=_dec(payload.get("price")),
                amount=_dec(payload.get("amount")),
                filled_amount=_dec(payload.get("filled_amount")),
                status=status,
                opened_at=event_time,
                closed_at=event_time if status in ("filled", "cancelled") else None,
                last_synced_at=now,
                raw_payload=payload,
            )
            self._db.add(order)
            self._db.flush()
            return 1

    def _update_positions(self, strategy_run_id: uuid.UUID) -> None:
        """Rebuild positions from open trades."""
        # Oldest first, so a position's own open time is its earliest trade rather than
        # whatever the scan happened to return first. Rows with no open time sort last.
        open_trades = list(self._db.scalars(
            select(ExecutionTrade)
            .where(and_(
                ExecutionTrade.strategy_run_id == strategy_run_id,
                ExecutionTrade.status == "open",
            ))
            .order_by(
                ExecutionTrade.opened_at.is_(None),
                ExecutionTrade.opened_at.asc(),
                ExecutionTrade.id.asc(),
            )
        ).all())

        # Group by symbol and direction: a long and a short on one symbol are two positions and
        # netting them would report an exposure nobody holds.
        by_key: dict[tuple[str, str | None], list[ExecutionTrade]] = {}
        for t in open_trades:
            by_key.setdefault((t.symbol, t.side), []).append(t)

        now = _utcnow()
        for (symbol, side), trades in by_key.items():
            side_match = (
                ExecutionPosition.position_side.is_(None)
                if side is None
                else ExecutionPosition.position_side == side
            )
            existing_pos = self._db.scalars(
                select(ExecutionPosition).where(and_(
                    ExecutionPosition.strategy_run_id == strategy_run_id,
                    ExecutionPosition.symbol == symbol,
                    ExecutionPosition.status == "open",
                    side_match,
                )).limit(1)
            ).first()

            total_amount = sum(float(t.amount or 0) for t in trades)
            avg_entry = sum(float(t.open_rate or 0) * float(t.amount or 0) for t in trades)
            avg_entry = avg_entry / total_amount if total_amount > 0 else 0
            total_pnl = sum(float(t.profit_abs or 0) for t in trades)

            if existing_pos:
                existing_pos.amount = _dec(total_amount)
                existing_pos.entry_price = _dec(avg_entry)
                existing_pos.unrealized_pnl = _dec(total_pnl)
                existing_pos.latest_ledger_event_id = trades[-1].latest_ledger_event_id
                existing_pos.updated_at = now
            else:
                pos = ExecutionPosition(
                    latest_ledger_event_id=trades[-1].latest_ledger_event_id,
                    strategy_run_id=strategy_run_id,
                    exchange="binance",
                    symbol=symbol,
                    position_side=side,
                    amount=_dec(total_amount),
                    entry_price=_dec(avg_entry),
                    unrealized_pnl=_dec(total_pnl),
                    status="open",
                    opened_at=trades[0].opened_at,
                    updated_at=now,
                )
                self._db.add(pos)

        # Close positions whose symbol and direction no longer have an open trade
        all_open_positions = list(self._db.scalars(
            select(ExecutionPosition).where(and_(
                ExecutionPosition.strategy_run_id == strategy_run_id,
                ExecutionPosition.status == "open",
            ))
        ).all())
        for pos in all_open_positions:
            if (pos.symbol, pos.position_side) not in by_key:
                pos.status = "closed"
                pos.updated_at = now
