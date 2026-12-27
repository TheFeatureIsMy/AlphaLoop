"""Unified Simulated Paper Broker — bridges Signal Paper Ledger into the standard BrokerExecutionService protocol."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.domain.paper_signal import PaperSignalPosition
from app.services.market_data_bus import market_data_bus

DEFAULT_PAPER_STARTING_EQUITY = 100_000.0


class PaperBrokerService:
    """Manages unified simulated multi-asset orders & positions via PaperSignalPosition ledger."""

    async def get_account_summary(self, db: Session, *, tenant_id: int | None) -> dict[str, Any]:
        q = db.query(PaperSignalPosition)
        if tenant_id is not None:
            q = q.filter((PaperSignalPosition.tenant_id == tenant_id) | (PaperSignalPosition.tenant_id.is_(None)))
        all_rows = q.all()
        realized = sum(float(r.pnl_usdt or 0.0) for r in all_rows if r.status == "closed")
        unrealized = sum(float(r.pnl_usdt or 0.0) for r in all_rows if r.status == "open")
        used_margin = sum(float(r.size_usdt or 0.0) for r in all_rows if r.status == "open")
        equity = DEFAULT_PAPER_STARTING_EQUITY + realized + unrealized
        buying_power = max(0.0, equity - used_margin)
        return {
            "provider": "paper",
            "mode": "paper",
            "currency": "USD",
            "equity": round(equity, 2),
            "cash": round(buying_power, 2),
            "buying_power": round(buying_power, 2),
            "realized_pnl": round(realized, 2),
            "unrealized_pnl": round(unrealized, 2),
            "open_count": sum(1 for r in all_rows if r.status == "open"),
            "closed_count": sum(1 for r in all_rows if r.status == "closed"),
        }

    async def place_paper_order(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        symbol: str,
        side: str,
        qty: float,
        limit_price: float | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        source_type: str = "unified_paper",
        reduce_only: bool = False,
    ) -> dict[str, Any]:
        clean_sym = symbol.strip().upper()
        clean_side = "short" if str(side).lower() in ("sell", "short") else "long"

        # Resolve execution fill price
        fill_price = float(limit_price) if limit_price and limit_price > 0 else 0.0
        if fill_price <= 0:
            q = await market_data_bus.get_quote(clean_sym)
            if q and float(q.get("price") or 0) > 0:
                fill_price = float(q["price"])
        if fill_price <= 0:
            raise ValueError(f"Unable to resolve real-time fill price for {clean_sym}")

        # If reduce_only or closing opposite open position, close matching open paper position
        open_q = db.query(PaperSignalPosition).filter(
            PaperSignalPosition.symbol == clean_sym,
            PaperSignalPosition.status == "open",
        )
        if tenant_id is not None:
            open_q = open_q.filter((PaperSignalPosition.tenant_id == tenant_id) | (PaperSignalPosition.tenant_id.is_(None)))
        existing_opposite = open_q.filter(PaperSignalPosition.side != clean_side).first()
        if reduce_only or existing_opposite is not None:
            target = existing_opposite or open_q.first()
            if target is not None:
                entry = float(target.entry_price or fill_price)
                raw_ret = (fill_price - entry) / entry if entry > 0 else 0.0
                signed = -raw_ret if target.side == "short" else raw_ret
                target.current_price = fill_price
                target.exit_price = fill_price
                target.pnl_pct = round(signed * 100.0, 4)
                target.pnl_usdt = round(signed * float(target.size_usdt or 1000.0), 2)
                target.status = "closed"
                target.exit_reason = "paper_broker_close"
                target.closed_at = datetime.now(timezone.utc)
                db.flush()
                return {
                    "provider": "paper",
                    "order_id": f"paper-close-{target.id}",
                    "symbol": clean_sym,
                    "side": side,
                    "qty": qty,
                    "fill_price": fill_price,
                    "status": "filled",
                    "realized_pnl": target.pnl_usdt,
                    "mode": "paper",
                }
            if reduce_only:
                raise ValueError(f"No open paper position found for {clean_sym} to close")

        size_usdt = round(max(10.0, float(qty) * fill_price), 2)
        sl = stop_loss if (stop_loss and stop_loss > 0) else (
            round(fill_price * 0.97, 6) if clean_side == "long" else round(fill_price * 1.03, 6)
        )
        tp = take_profit if (take_profit and take_profit > 0) else (
            round(fill_price * 1.06, 6) if clean_side == "long" else round(fill_price * 0.94, 6)
        )
        pos = PaperSignalPosition(
            tenant_id=tenant_id,
            signal_id=uuid.uuid4(),
            symbol=clean_sym,
            source_type=source_type,
            side=clean_side,
            entry_price=fill_price,
            current_price=fill_price,
            stop_loss=sl,
            take_profit=tp,
            size_usdt=size_usdt,
            status="open",
            pnl_pct=0.0,
            pnl_usdt=0.0,
        )
        db.add(pos)
        db.flush()
        return {
            "provider": "paper",
            "order_id": f"paper-{pos.id}",
            "position_id": str(pos.id),
            "symbol": clean_sym,
            "side": side,
            "qty": qty,
            "fill_price": fill_price,
            "stop_loss": sl,
            "take_profit": tp,
            "notional_usd": size_usdt,
            "status": "filled",
            "mode": "paper",
        }
