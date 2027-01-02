from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.domain.order import ExecutionOrder, ExecutionPosition
from app.models.user import User
from app.schemas.api import OrderResponse, PositionResponse
from app.security.deps import get_current_tenant_id, get_optional_user, parse_tenant_int
from app.services.freqtrade_db import freqtrade_db

router = APIRouter(prefix="/api", tags=["orders"])
logger = logging.getLogger(__name__)

# Freqtrade persists no live unrealized PnL for an open trade and a row that carries
# none cannot have one derived here, so `unrealized_pnl` is unmeasured rather than a
# measured zero. The numeric field stays for decoder compatibility and the reason
# travels in `data_source.detail`; /api/execution/orders-positions has the live figure.
UNREALIZED_PNL_UNMEASURED = (
    "unrealized_pnl_unmeasured: no current price is available for this row; "
    "read /api/execution/orders-positions for the live figure"
)
# Slippage is the gap between a signal price and a fill price; neither pair is stored
# for these rows, so it is unmeasured rather than a measured zero.
SLIPPAGE_UNMEASURED = (
    "slippage_unmeasured: no signal price and fill price pair is stored for this row"
)
QUANTITY_UNMEASURED = "quantity_unmeasured: no filled quantity is stored for this row"
SIDE_UNMEASURED = "side_unmeasured: no position side is stored for this row"
ENTRY_PRICE_UNMEASURED = "entry_price_unmeasured: no entry price is stored for this row"


def _unavailable(reason: str) -> HTTPException:
    """An unreadable source is not an empty one: never render it as `[]`."""
    return HTTPException(
        status_code=503,
        detail={
            "state": "data_source_unavailable",
            "reason_codes": ["data_source_unavailable", reason],
        },
    )


def _tenant_execution_orders(db: Session, tenant_id: int | None, limit: int) -> list[ExecutionOrder]:
    if tenant_id is None:
        return []
    return (
        db.query(ExecutionOrder)
        .filter(ExecutionOrder.tenant_id == tenant_id)
        .order_by(ExecutionOrder.last_synced_at.desc())
        .limit(limit)
        .all()
    )


def _tenant_open_positions(db: Session, tenant_id: int | None) -> list[ExecutionPosition]:
    if tenant_id is None:
        return []
    return (
        db.query(ExecutionPosition)
        .filter(
            ExecutionPosition.tenant_id == tenant_id,
            ExecutionPosition.status == "open",
        )
        .order_by(ExecutionPosition.updated_at.desc())
        .all()
    )


@router.get("/orders", response_model=list[OrderResponse])
def list_orders(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    if settings.auth_required and (user is None or not user.is_superuser):
        tid = parse_tenant_int(tenant_raw)
        if tid is None:
            # Nothing was read; an empty list would claim "this tenant has no orders".
            raise _unavailable("tenant_ledger_unreadable")
        rows = _tenant_execution_orders(db, tid, limit)
        out: list[OrderResponse] = []
        for idx, r in enumerate(rows, start=1):
            px = float(r.price) if r.price is not None else None
            qty = float(r.amount) if r.amount is not None else 0.0
            fee_cost = float((r.fee or {}).get("cost") or 0.0) if isinstance(r.fee, dict) else 0.0
            unmeasured = [SLIPPAGE_UNMEASURED]
            if r.amount is None:
                unmeasured.append(QUANTITY_UNMEASURED)
            out.append(OrderResponse(
                id=idx,
                strategy_id=1,
                symbol=r.symbol,
                side=r.side,
                order_type=r.order_type or "market",
                quantity=qty,
                price=px,
                filled_price=px,
                fee=fee_cost,
                slippage=0.0,
                timestamp=r.opened_at or r.last_synced_at or datetime.now(timezone.utc),
                status=r.status,
                profit=None,
                pnl_pct=None,
                data_source={
                    "source": "tenant_execution_orders",
                    "simulated": False,
                    "available": True,
                    "detail": "; ".join(unmeasured),
                },
            ))
        return out

    source = freqtrade_db.source_status()
    if not source.get("available"):
        # An unreadable trade database is not "no orders".
        raise _unavailable("freqtrade_db_unavailable")

    try:
        trades = freqtrade_db.get_trades(limit=limit)
    except Exception as e:
        logger.exception("freqtrade_db.get_trades failed: %s", e)
        raise _unavailable(type(e).__name__)

    if not trades:
        return []

    if source.get("detail") is None:
        source = {**source, "detail": SLIPPAGE_UNMEASURED}
    for trade in trades:
        trade["data_source"] = source

    result = []
    for t in trades:
        result.append(OrderResponse(
            id=t["id"],
            strategy_id=t.get("strategy_id", 1),
            symbol=t["symbol"],
            side=t["side"],
            order_type=t.get("order_type", "market"),
            quantity=t.get("quantity", 0),
            price=t.get("price"),
            filled_price=t.get("filled_price"),
            fee=t.get("fee", 0) or 0,
            slippage=t.get("slippage", 0) or 0,
            timestamp=t["timestamp"],
            status=t["status"],
            profit=t.get("profit"),
            pnl_pct=t.get("pnl_pct"),
            data_source=t.get("data_source"),
        ))
    return result


@router.get("/positions", response_model=list[PositionResponse])
def list_positions(
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    if settings.auth_required and (user is None or not user.is_superuser):
        tid = parse_tenant_int(tenant_raw)
        if tid is None:
            raise _unavailable("tenant_ledger_unreadable")
        # An order is not a position: a pending sell order says nothing about holding a
        # short, and open positions live in `execution_positions`.
        rows = _tenant_open_positions(db, tid)
        out: list[PositionResponse] = []
        for idx, r in enumerate(rows, start=1):
            unmeasured: list[str] = []
            if r.unrealized_pnl is None:
                unmeasured.append(UNREALIZED_PNL_UNMEASURED)
            if r.position_side is None:
                unmeasured.append(SIDE_UNMEASURED)
            if r.amount is None:
                unmeasured.append(QUANTITY_UNMEASURED)
            if r.entry_price is None:
                unmeasured.append(ENTRY_PRICE_UNMEASURED)
            out.append(PositionResponse(
                id=idx,
                user_id=user.id if user else 1,
                strategy_id=None,
                symbol=r.symbol,
                side=r.position_side or "unknown",
                quantity=float(r.amount) if r.amount is not None else 0.0,
                avg_price=float(r.entry_price) if r.entry_price is not None else 0.0,
                unrealized_pnl=float(r.unrealized_pnl) if r.unrealized_pnl is not None else 0.0,
                stop_loss_price=None,
                take_profit_price=None,
                status=r.status,
                opened_at=r.opened_at or r.updated_at or datetime.now(timezone.utc),
                closed_at=None,
                data_source={
                    "source": "tenant_execution_positions",
                    "simulated": False,
                    "available": True,
                    "detail": "; ".join(unmeasured),
                },
            ))
        return out

    source = freqtrade_db.source_status()
    if not source.get("available"):
        # An unreadable trade database is not "no positions".
        raise _unavailable("freqtrade_db_unavailable")

    try:
        trades = freqtrade_db.get_open_trades()
    except Exception as e:
        logger.exception("freqtrade_db.get_open_trades failed: %s", e)
        raise _unavailable(type(e).__name__)

    if not trades:
        return []

    source = {**source, "detail": UNREALIZED_PNL_UNMEASURED}
    for trade in trades:
        trade["data_source"] = source

    result = []
    for t in trades:
        result.append(PositionResponse(
            id=t["id"],
            user_id=t.get("user_id", 1),
            strategy_id=t.get("strategy_id"),
            symbol=t["symbol"],
            side=t.get("side", "long"),
            quantity=t.get("quantity", 0),
            avg_price=t.get("avg_price", 0),
            unrealized_pnl=t.get("unrealized_pnl", 0) or 0,
            stop_loss_price=t.get("stop_loss_price"),
            take_profit_price=None,
            status=t.get("status", "open"),
            opened_at=t["opened_at"],
            closed_at=None,
            data_source=t.get("data_source"),
        ))
    return result
