"""Execution BFF — Center + Orders/Positions + Emergency + Trade Trace/Labels/Review"""
import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.deps import get_current_tenant_id, parse_tenant_int, require_tenant_admin, require_trader_role
from app.security.execution_access import get_execution_client
from app.security.secret_redactor import redact_secrets
from app.services.broker_execution_service import BrokerExecutionService
from app.services.freqtrade_client import FreqtradeClient
from app.services.providers.base import published_number
from app.schemas.execution_bff import (
    BatchActionResponse, CancelResponse, CloseResponse, ExecutionCenterResponse,
    ExecutionSession, OrdersPositionsResponse, OrderResponse, PositionResponse,
    ReconciliationBusResponse, ReconciliationRun, CommandBusEvent,
)
from app.schemas.common import AvailableAction

router = APIRouter(prefix="/api/execution", tags=["execution-bff"])
logger = logging.getLogger(__name__)


def _freqtrade_position(trade: dict, trade_id: str, pair: str, side: str) -> PositionResponse:
    """One open freqtrade trade as a position.

    ``current_rate`` is the mark price; when freqtrade omits it the entry price must not
    stand in for it, so the mark price stays unknown instead of echoing the cost basis.
    """
    entry_price = float(trade.get("open_rate") or 0)
    amount = float(trade.get("amount") or 0)
    current_rate = published_number(trade.get("current_rate"))
    profit_abs = published_number(trade.get("profit_abs"))
    profit_ratio = published_number(trade.get("profit_ratio"))
    return PositionResponse(
        id=f"pos-ft-{trade_id}",
        symbol=pair,
        side=side,
        avg_entry_price=entry_price,
        current_price=current_rate if current_rate is not None else 0.0,
        current_price_known=current_rate is not None,
        quantity=amount,
        unrealized_pnl=profit_abs if profit_abs is not None else 0.0,
        unrealized_pnl_known=profit_abs is not None,
        # freqtrade publishes profit_ratio as a fraction; the wire field is a percent.
        unrealized_pnl_pct=profit_ratio * 100 if profit_ratio is not None else 0.0,
        unrealized_pnl_pct_known=profit_ratio is not None,
        stop_loss=trade.get("stop_loss"),
        take_profit=trade.get("take_profit"),
        freqtrade_trade_id=trade_id,
    )


# ---------------------------------------------------------------------------
# Endpoints — Execution Center / Orders / Positions / Emergency
# ---------------------------------------------------------------------------

async def _direct_broker_fallback_center(
    db: Session,
    tenant_id: int | None,
) -> dict | None:
    """When Freqtrade is offline, fall back gracefully to connected direct exchanges (OKX / Alpaca / Futu)."""
    t0 = time.time()
    try:
        overview = await BrokerExecutionService().get_overview(db, tenant_id=tenant_id)
    except Exception:
        return None
    accounts = overview.get("accounts") or []
    if not accounts:
        return None
    latency_ms = int((time.time() - t0) * 1000)
    positions = overview.get("positions") or []
    orders = overview.get("orders") or []
    open_orders = [
        o for o in orders
        if str(o.get("status") or "").lower() in ("open", "live", "new", "submitted", "accepted", "partially_filled")
    ]

    provider_counts: dict[str, int] = {}
    for acc in accounts:
        key = str(acc.get("provider") or "")
        provider_counts[key] = provider_counts.get(key, 0) + 1

    def _matches(item: dict, acc: dict) -> bool:
        """Match a position/order to its owning account.

        Every adapter stamps ``provider``; only some stamp an ``account_id``.  When
        the item carries one it must match the account's, otherwise provider-only
        matching makes two accounts on the same exchange count each other's rows.
        """
        if str(item.get("provider") or "") != str(acc.get("provider") or ""):
            return False
        item_account = str(item.get("account_id") or "")
        if item_account:
            return item_account == str(acc.get("account_id") or "")
        return True

    def _ambiguous(provider: str) -> bool:
        """True when >1 account shares this provider and no row carries an account id.

        ``BrokerExecutionService.get_overview`` flattens all configured accounts into
        one list, and the adapters emit no per-account discriminator on positions or
        orders, so the rows cannot be split without inventing one.
        """
        if provider_counts.get(provider, 0) <= 1:
            return False
        return not any(
            str(item.get("account_id") or "")
            for item in (*positions, *open_orders)
            if str(item.get("provider") or "") == provider
        )

    reason_codes = ["direct_broker_active"]
    for provider, count in provider_counts.items():
        if count > 1 and _ambiguous(provider):
            reason_codes.append("session_attribution_ambiguous")
            break

    sessions = [
        ExecutionSession(
            run_id=f"broker-{acc.get('provider', 'cex')}-{i}",
            strategy_name=f"{str(acc.get('provider') or '').upper()} Direct API ({acc.get('account_id') or acc.get('mode') or 'live'})",
            mode=str(acc.get("mode") or "live"),
            status="running",
            symbol=str(acc.get("currency") or "USD"),
            open_positions=sum(1 for p in positions if _matches(p, acc)),
            pending_orders=sum(1 for o in open_orders if _matches(o, acc)),
        )
        for i, acc in enumerate(accounts)
    ]
    return ExecutionCenterResponse(
        state="healthy",
        reason_codes=reason_codes,
        available_actions=[
            AvailableAction(type="emergency_stop", enabled=True, label="紧急停止", confirm_required=True),
        ],
        sessions=sessions,
        total_running=len(sessions),
        total_open_positions=len(positions),
        total_pending_orders=len(open_orders),
        freqtrade_heartbeat="direct_broker",
        execution_latency_ms=latency_ms,
    ).model_dump()


async def _direct_broker_fallback_orders(
    db: Session,
    tenant_id: int | None,
) -> dict | None:
    """Populate /api/execution/orders from connected direct exchanges (OKX / Alpaca / Futu) when Freqtrade is offline."""
    try:
        overview = await BrokerExecutionService().get_overview(db, tenant_id=tenant_id)
    except Exception:
        return None
    accounts = overview.get("accounts") or []
    if not accounts:
        return None
    positions: list[PositionResponse] = []
    for i, p in enumerate(overview.get("positions") or []):
        entry = float(p.get("avg_entry_price") or 0)
        qty = float(p.get("qty") or 0)
        side = str(p.get("side") or "long")
        published_curr = published_number(p.get("current_price"))
        published_upnl = published_number(p.get("unrealized_pnl"))
        published_pct = published_number(p.get("unrealized_pnl_pct"))
        curr = published_curr if published_curr is not None else 0.0
        upnl = published_upnl if published_upnl is not None else 0.0
        upnl_pct = published_pct if published_pct is not None else 0.0
        pct_known = published_pct is not None
        if not pct_known and entry > 0:
            # Only a published figure may be derived from; an unknown input stays unknown.
            if published_curr is not None and published_curr > 0:
                raw_pct = ((published_curr - entry) / entry) * 100.0
                upnl_pct = -raw_pct if side == "short" else raw_pct
                pct_known = True
            elif qty > 0 and published_upnl is not None and published_upnl != 0.0:
                upnl_pct = (published_upnl / (entry * abs(qty))) * 100.0
                pct_known = True
        positions.append(
            PositionResponse(
                id=f"pos-{p.get('provider', 'cex')}-{i}",
                symbol=str(p.get("symbol") or ""),
                side=side,
                avg_entry_price=entry,
                current_price=curr,
                current_price_known=published_curr is not None,
                quantity=qty,
                unrealized_pnl=upnl,
                unrealized_pnl_known=published_upnl is not None,
                unrealized_pnl_pct=round(upnl_pct, 2),
                unrealized_pnl_pct_known=pct_known,
            )
        )
    orders = [
        OrderResponse(
            id=f"ord-{o.get('provider', 'cex')}-{o.get('order_id', i)}",
            symbol=str(o.get("symbol") or ""),
            side=str(o.get("side") or "buy"),
            type=str(o.get("order_type") or "limit"),
            quantity=float(o.get("qty") or 0),
            price=o.get("limit_price"),
            status=str(o.get("status") or "open"),
            exchange_order_id=str(o.get("order_id") or ""),
        )
        for i, o in enumerate(overview.get("orders") or [])
        if str(o.get("status") or "").lower() in ("open", "live", "new", "submitted", "accepted", "partially_filled")
    ]
    return OrdersPositionsResponse(
        state="healthy",
        reason_codes=["direct_broker_active"],
        available_actions=[
            AvailableAction(type="cancel_all_orders", enabled=len(orders) > 0, label="取消所有挂单", confirm_required=True),
            AvailableAction(type="force_close_all", enabled=len(positions) > 0, label="强制平仓所有", confirm_required=True),
        ],
        orders=orders,
        positions=positions,
    ).model_dump()


@router.get("/center", response_model=ExecutionCenterResponse)
async def get_execution_center(
    ft: FreqtradeClient = Depends(get_execution_client),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    try:
        from app.services.freqtrade_client import FreqtradeClient


        # Measure heartbeat latency
        t0 = time.time()
        is_alive = await ft.ping()
        latency_ms = int((time.time() - t0) * 1000)

        heartbeat = "healthy" if is_alive else "unhealthy"

        # Get open trades / positions from Freqtrade
        status_data = await ft.get_status()

        # status_data may be a list of trades or a dict with error
        if not FreqtradeClient.is_success(status_data):
            direct = await _direct_broker_fallback_center(db, tenant_id)
            if direct is not None:
                return direct
            return ExecutionCenterResponse(
                state="degraded",
                reason_codes=["freqtrade_status_error"],
                available_actions=[
                    AvailableAction(type="emergency_stop", enabled=True, label="紧急停止", confirm_required=True),
                ],
                sessions=[],
                total_running=0,
                total_open_positions=0,
                total_pending_orders=0,
                freqtrade_heartbeat=heartbeat,
                execution_latency_ms=latency_ms,
            ).model_dump()

        trades = status_data if isinstance(status_data, list) else status_data.get("trades", [])

        sessions: list[ExecutionSession] = []
        total_positions = 0
        total_orders = 0

        for i, trade in enumerate(trades):
            trade_id = trade.get("trade_id", f"ft-{i}")
            pair = trade.get("pair", "UNKNOWN")
            is_open = trade.get("is_open", True)
            trade_status = "running" if is_open else "closed"

            orders_count = len(trade.get("orders", []))
            open_orders = sum(1 for o in trade.get("orders", []) if o.get("status") == "open")

            sessions.append(ExecutionSession(
                run_id=f"ft-trade-{trade_id}",
                strategy_name=trade.get("strategy", ""),
                mode="live_small",
                status=trade_status,
                symbol=pair,
                open_positions=1 if is_open else 0,
                pending_orders=open_orders,
            ))
            if is_open:
                total_positions += 1
            total_orders += open_orders

        running_count = sum(1 for s in sessions if s.status == "running")

        return ExecutionCenterResponse(
            state="running" if running_count > 0 else "idle",
            reason_codes=[],
            available_actions=[
                AvailableAction(type="emergency_stop", enabled=True, label="紧急停止", confirm_required=True),
            ],
            sessions=sessions,
            total_running=running_count,
            total_open_positions=total_positions,
            total_pending_orders=total_orders,
            freqtrade_heartbeat=heartbeat,
            execution_latency_ms=latency_ms,
        ).model_dump()
    except Exception as e:
        direct = await _direct_broker_fallback_center(db, tenant_id)
        if direct is not None:
            return direct
        logger.exception("[execution-center] FreqtradeClient unavailable: %s", e)
        return ExecutionCenterResponse(
            state="data_source_unavailable",
            reason_codes=["data_source_unavailable", type(e).__name__],
            available_actions=[
                AvailableAction(type="emergency_stop", enabled=True, label="紧急停止", confirm_required=True),
            ],
            sessions=[],
            total_running=0,
            total_open_positions=0,
            total_pending_orders=0,
            freqtrade_heartbeat="unknown",
            execution_latency_ms=None,
        ).model_dump()


@router.get("/orders", response_model=OrdersPositionsResponse)
async def get_orders_positions(
    ft: FreqtradeClient = Depends(get_execution_client),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    try:
        from app.services.freqtrade_client import FreqtradeClient

        status_data = await ft.get_status()

        if not FreqtradeClient.is_success(status_data):
            direct = await _direct_broker_fallback_orders(db, tenant_id)
            if direct is not None:
                return direct
            raise ValueError("Freqtrade status error")

        trades = status_data if isinstance(status_data, list) else status_data.get("trades", [])

        orders: list[OrderResponse] = []
        positions: list[PositionResponse] = []

        for trade in trades:
            trade_id = str(trade.get("trade_id", ""))
            pair = trade.get("pair", "UNKNOWN")
            is_open = trade.get("is_open", True)

            if is_open:
                side = "long" if trade.get("is_short", False) is False else "short"
                positions.append(_freqtrade_position(trade, trade_id, pair, side))

            for order in trade.get("orders", []):
                order_status = order.get("status", "unknown")
                if order_status in ("open", "pending"):
                    orders.append(OrderResponse(
                        id=f"ord-ft-{order.get('order_id', '')}",
                        symbol=pair,
                        side=order.get("side", "buy"),
                        type=order.get("order_type", "limit"),
                        quantity=float(order.get("amount", 0)),
                        price=order.get("price"),
                        status=order_status,
                        exchange_order_id=str(order.get("order_id", "")),
                        freqtrade_trade_id=trade_id,
                    ))

        return OrdersPositionsResponse(
            state="healthy",
            reason_codes=[],
            available_actions=[
                AvailableAction(type="cancel_all_orders", enabled=True, label="取消所有挂单", confirm_required=True),
                AvailableAction(type="force_close_all", enabled=True, label="强制平仓所有", confirm_required=True),
            ],
            orders=orders,
            positions=positions,
        ).model_dump()
    except Exception as e:
        direct = await _direct_broker_fallback_orders(db, tenant_id)
        if direct is not None:
            return direct
        logger.exception("[execution-orders] FreqtradeClient unavailable: %s", e)
        return OrdersPositionsResponse(
            state="data_source_unavailable",
            reason_codes=["data_source_unavailable", type(e).__name__],
            available_actions=[
                AvailableAction(type="cancel_all_orders", enabled=True, label="取消所有挂单", confirm_required=True),
                AvailableAction(type="force_close_all", enabled=True, label="强制平仓所有", confirm_required=True),
            ],
            orders=[],
            positions=[],
        ).model_dump()


@router.get("/positions", response_model=OrdersPositionsResponse)
async def get_positions(
    ft: FreqtradeClient = Depends(get_execution_client),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    try:
        from app.services.freqtrade_client import FreqtradeClient

        status_data = await ft.get_status()

        if not FreqtradeClient.is_success(status_data):
            direct = await _direct_broker_fallback_orders(db, tenant_id)
            if direct is not None:
                return direct
            raise ValueError("Freqtrade status error")

        trades = status_data if isinstance(status_data, list) else status_data.get("trades", [])

        positions: list[PositionResponse] = []

        for trade in trades:
            trade_id = str(trade.get("trade_id", ""))
            pair = trade.get("pair", "UNKNOWN")
            is_open = trade.get("is_open", True)

            if is_open:
                side = "long" if trade.get("is_short", False) is False else "short"
                positions.append(_freqtrade_position(trade, trade_id, pair, side))

        return OrdersPositionsResponse(
            state="healthy",
            reason_codes=[],
            available_actions=[
                AvailableAction(type="cancel_all_orders", enabled=True, label="取消所有挂单", confirm_required=True),
                AvailableAction(type="force_close_all", enabled=True, label="强制平仓所有", confirm_required=True),
            ],
            orders=[],
            positions=positions,
        ).model_dump()
    except Exception as e:
        direct = await _direct_broker_fallback_orders(db, tenant_id)
        if direct is not None:
            return direct
        logger.exception("[execution-positions] FreqtradeClient unavailable: %s", e)
        return OrdersPositionsResponse(
            state="data_source_unavailable",
            reason_codes=["data_source_unavailable", type(e).__name__],
            available_actions=[
                AvailableAction(type="cancel_all_orders", enabled=True, label="取消所有挂单", confirm_required=True),
                AvailableAction(type="force_close_all", enabled=True, label="强制平仓所有", confirm_required=True),
            ],
            orders=[],
            positions=[],
        ).model_dump()



@router.post("/orders/{order_id}/cancel", response_model=CancelResponse)
async def cancel_single_order(
    order_id: str,
    client: FreqtradeClient = Depends(get_execution_client),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    _role=Depends(require_trader_role),
):
    tenant_id = parse_tenant_int(tenant_raw)
    try:
        parts = order_id.split("-", 2)
        if len(parts) == 3 and parts[0] == "ord" and parts[1] and parts[1] != "ft" and not parts[1].isdigit() and parts[2]:
            # Direct broker order ID format: ord-{provider}-{exchange_order_id}
            provider_name, raw_order_id = parts[1], parts[2]
            broker_svc = BrokerExecutionService()
            symbol: str | None = None
            try:
                ov = await broker_svc.get_overview(db, tenant_id=tenant_id)
                for o in ov.get("orders") or []:
                    if str(o.get("provider")) == provider_name and str(o.get("order_id")) == raw_order_id:
                        symbol = str(o.get("symbol") or "") or None
                        break
            except Exception:
                pass
            await broker_svc.cancel_order(
                db,
                tenant_id=tenant_id,
                provider_name=provider_name,
                order_id=raw_order_id,
                symbol=symbol,
            )
            return CancelResponse(cancelled_order_id=order_id, status="cancelled", reason_codes=[])

        ft_order_id = order_id[len("ord-ft-"):] if order_id.startswith("ord-ft-") else order_id
        res = await client.cancel_order(ft_order_id)
        if not FreqtradeClient.is_success(res):
            raise RuntimeError(f"Freqtrade cancel_order failed: {res}")
        return CancelResponse(cancelled_order_id=order_id, status="cancelled", reason_codes=[])
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("[cancel-order] failed: %s", redact_secrets(str(e)))
        raise HTTPException(status_code=502, detail={"code": "cancel_order_failed", "message": redact_secrets(str(e))[:240]})


@router.post("/positions/{position_id}/close", response_model=CloseResponse)
async def close_single_position(
    position_id: str,
    client: FreqtradeClient = Depends(get_execution_client),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    _role=Depends(require_trader_role),
):
    tenant_id = parse_tenant_int(tenant_raw)
    try:
        parts = position_id.split("-", 2)
        if len(parts) == 3 and parts[0] == "pos" and parts[1] and parts[1] != "ft" and not parts[1].isdigit() and parts[2]:
            # Direct broker position ID format: pos-{provider}-{index}
            provider_name, idx_str = parts[1], parts[2]
            broker_svc = BrokerExecutionService()
            ov = await broker_svc.get_overview(db, tenant_id=tenant_id)
            all_pos = ov.get("positions") or []
            target = None
            if idx_str.isdigit() and int(idx_str) < len(all_pos):
                cand = all_pos[int(idx_str)]
                if str(cand.get("provider")) == provider_name:
                    target = cand
            if target is None:
                target = next(
                    (p for p in all_pos if str(p.get("provider")) == provider_name and str(p.get("symbol")) == idx_str),
                    None,
                )
            if target is None:
                raise HTTPException(status_code=404, detail=f"Direct broker position '{position_id}' not found")
            close_side = "sell" if str(target.get("side") or "long").lower() == "long" else "buy"
            await broker_svc.place_order(
                db,
                tenant_id=tenant_id,
                symbol=str(target.get("symbol")),
                side=close_side,
                qty=abs(float(target.get("qty") or 0)),
                order_type="market",
                provider_name=provider_name,
                reduce_only=True,
            )
            return CloseResponse(closed_position_id=position_id, status="closed", reason_codes=[])

        ft_trade_id = position_id[len("pos-ft-"):] if position_id.startswith("pos-ft-") else position_id
        res = await client.forceexit(ft_trade_id)
        if not FreqtradeClient.is_success(res):
            raise RuntimeError(f"Freqtrade forceexit failed: {res}")
        return CloseResponse(closed_position_id=position_id, status="closed", reason_codes=[])
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("[close-position] failed: %s", redact_secrets(str(e)))
        raise HTTPException(status_code=502, detail={"code": "close_position_failed", "message": redact_secrets(str(e))[:240]})


@router.post("/orders/cancel-all", response_model=BatchActionResponse)
async def cancel_all_orders(
    client: FreqtradeClient = Depends(get_execution_client),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    _role=Depends(require_trader_role),
):
    tenant_id = parse_tenant_int(tenant_raw)
    try:
        status_data = await client.get_status()
        if FreqtradeClient.is_success(status_data):
            trades = status_data if isinstance(status_data, list) else status_data.get("trades", [])
            order_ids = []
            for trade in trades:
                for order in trade.get("orders", []):
                    if order.get("status") in ("open", "pending"):
                        order_ids.append(order["order_id"])

            for oid in order_ids:
                await client.cancel_order(oid)

            return BatchActionResponse(affected_count=len(order_ids), status="cancelled", reason_codes=[])

        # Fall back to connected direct brokers (OKX / Alpaca / Futu)
        broker_svc = BrokerExecutionService()
        ov = await broker_svc.get_overview(db, tenant_id=tenant_id)
        open_orders = [
            o for o in (ov.get("orders") or [])
            if str(o.get("status") or "").lower() in ("open", "live", "new", "submitted", "accepted", "partially_filled")
        ]
        cancelled = 0
        for o in open_orders:
            await broker_svc.cancel_order(
                db,
                tenant_id=tenant_id,
                provider_name=str(o.get("provider")),
                order_id=str(o.get("order_id")),
                symbol=str(o.get("symbol") or "") or None,
            )
            cancelled += 1
        return BatchActionResponse(affected_count=cancelled, status="cancelled", reason_codes=[])
    except Exception as e:
        logger.exception("[cancel-all] failed: %s", redact_secrets(str(e)))
        raise HTTPException(status_code=502, detail={"code": "cancel_all_failed", "message": redact_secrets(str(e))[:240]})


@router.post("/positions/force-close-all", response_model=BatchActionResponse)
async def force_close_all_positions(
    client: FreqtradeClient = Depends(get_execution_client),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    _role=Depends(require_trader_role),
):
    tenant_id = parse_tenant_int(tenant_raw)
    try:
        status_data = await client.get_status()
        if FreqtradeClient.is_success(status_data):
            trades = status_data if isinstance(status_data, list) else status_data.get("trades", [])
            open_trade_ids = [t["trade_id"] for t in trades if t.get("is_open", True)]

            for tid in open_trade_ids:
                await client.forceexit(tid)

            return BatchActionResponse(affected_count=len(open_trade_ids), status="closed", reason_codes=[])

        # Fall back to connected direct brokers (OKX / Alpaca / Futu)
        broker_svc = BrokerExecutionService()
        ov = await broker_svc.get_overview(db, tenant_id=tenant_id)
        closed = 0
        for p in ov.get("positions") or []:
            qty = abs(float(p.get("qty") or 0))
            if qty <= 0:
                continue
            close_side = "sell" if str(p.get("side") or "long").lower() == "long" else "buy"
            await broker_svc.place_order(
                db,
                tenant_id=tenant_id,
                symbol=str(p.get("symbol")),
                side=close_side,
                qty=qty,
                order_type="market",
                provider_name=str(p.get("provider")),
                reduce_only=True,
            )
            closed += 1
        return BatchActionResponse(affected_count=closed, status="closed", reason_codes=[])
    except Exception as e:
        logger.exception("[force-close-all] failed: %s", redact_secrets(str(e)))
        raise HTTPException(status_code=502, detail={"code": "force_close_all_failed", "message": redact_secrets(str(e))[:240]})


# ---------------------------------------------------------------------------
# Trade Trace / Labels / Review — real DB-backed endpoints
# ---------------------------------------------------------------------------

@router.get("/trades/{trade_id}/trace")
def get_trade_source_trace(
    trade_id: str,
    db: Session = Depends(get_db),
    _admin=Depends(require_tenant_admin),
):
    """Return the full source trace for a trade: Signal -> Strategy -> Snapshot -> RiskDecision -> Trade."""
    feature_snapshot_data = None
    runtime_snapshot_data = None

    try:
        from app.services.feature_snapshot_service import FeatureSnapshotService

        fs_svc = FeatureSnapshotService(db)

        # Try lookup by trade_intent_id first
        fs = None
        try:
            fs = fs_svc.get_by_trade(trade_id)
        except Exception:
            pass

        if fs:
            feature_snapshot_data = {
                "feature_snapshot_id": str(fs.id),
                "snapshot_at": fs.snapshot_at.isoformat() if fs.snapshot_at else None,
                "features": fs.technical_features,
                "structure_context": fs.structure_context,
                "mtf_guard_context": fs.mtf_guard_context,
                "ai_context": fs.ai_context,
                "risk_context": fs.risk_context,
                "liquidity_context": fs.liquidity_context,
            }

            # If we have a runtime_snapshot_id, load the decision snapshot
            if fs.runtime_snapshot_id:
                try:
                    from app.domain.runtime import DecisionSnapshot
                    ds = (
                        db.query(DecisionSnapshot)
                        .filter(DecisionSnapshot.snapshot_uid == fs.runtime_snapshot_id)
                        .first()
                    )
                    if ds:
                        runtime_snapshot_data = {
                            "snapshot_id": ds.snapshot_uid,
                            "decision": ds.final_decision,
                            "reason_codes": ds.reason_codes or [],
                            "mtf_guard_context": fs.mtf_guard_context,
                            "structure_context": ds.structure_context,
                            "ai_context": ds.ai_context,
                            "indicator_context": ds.indicator_context,
                        }
                except Exception:
                    logger.debug("DecisionSnapshot lookup failed for %s", fs.runtime_snapshot_id)
    except Exception as e:
        logger.exception("[trade-trace] DB lookup failed, returning empty trace: %s", e)

    # Build labels list
    labels_data = []
    try:
        from app.services.trade_reviewer import TradeReviewer
        label_rows = TradeReviewer.get_labels(db, trade_id)
        labels_data = [
            {
                "id": str(lbl.id),
                "label": lbl.label,
                "label_source": lbl.label_source,
                "confidence": float(lbl.confidence) if lbl.confidence is not None else None,
                "notes": lbl.notes,
                "created_at": lbl.created_at.isoformat() if lbl.created_at else None,
            }
            for lbl in label_rows
        ]
    except Exception:
        logger.debug("[trade-trace] label lookup failed for %s", trade_id)

    has_snapshot = runtime_snapshot_data is not None
    has_feature = feature_snapshot_data is not None

    return {
        "trade_id": trade_id,
        "trace": {
            "signal": {
                "signal_id": None,
                "source_type": None,
                "direction": None,
                "confidence": None,
                "status": None,
            },
            "strategy": {
                "strategy_id": feature_snapshot_data.get("features", {}).get("strategy_id") if has_feature else None,
                "strategy_name": None,
                "version_id": None,
                "version_no": None,
                "dsl_version": None,
            },
            "runtime_snapshot": runtime_snapshot_data or {
                "snapshot_id": None,
                "decision": None,
                "reason_codes": [],
                "mtf_guard_context": None,
                "structure_context": None,
                "ai_context": None,
            },
            "risk_decision": {
                "decision_type": None,
                "reason_code": None,
            },
            "execution": {
                "strategy_run_id": None,
                "run_mode": None,
                "entry_price": None,
                "exit_price": None,
                "pnl_pct": None,
            },
            "feature_snapshot": feature_snapshot_data or {
                "feature_snapshot_id": None,
                "features": None,
            },
        },
        "labels": labels_data,
        "available_actions": [
            {"type": "open_signal", "enabled": has_snapshot, "label": "查看信号"},
            {"type": "open_strategy", "enabled": has_snapshot, "label": "查看策略"},
            {"type": "open_snapshot", "enabled": has_snapshot, "label": "查看快照"},
            {"type": "add_review_label", "enabled": True, "label": "打标签"},
            {"type": "generate_shadow_strategy", "enabled": True, "label": "生成影子策略"},
        ],
    }


@router.post("/trades/{trade_id}/labels")
def add_trade_review_label(
    trade_id: str,
    body: dict,
    db: Session = Depends(get_db),
    _admin=Depends(require_tenant_admin),
):
    """Add a review label to a trade for failure clustering."""
    label = body.get("label", "")
    label_source = body.get("label_source", "human")
    confidence = body.get("confidence")
    notes = body.get("notes", "")

    if not label:
        return {"error": "label is required", "status": "error"}

    try:
        from app.services.trade_reviewer import TradeReviewer

        row = TradeReviewer.add_label(
            db=db,
            trade_id=trade_id,
            label=label,
            label_source=label_source,
            confidence=confidence,
            notes=notes,
            runtime_snapshot_id=body.get("runtime_snapshot_id"),
            feature_snapshot_id=body.get("feature_snapshot_id"),
        )
        db.commit()
        return {
            "trade_id": trade_id,
            "label_id": str(row.id),
            "label": row.label,
            "label_source": row.label_source,
            "confidence": float(row.confidence) if row.confidence is not None else None,
            "notes": row.notes,
            "result": "label_added",
        }
    except Exception as e:
        db.rollback()
        logger.exception("[add-label] DB write failed: %s", e)
        return {
            "trade_id": trade_id,
            "label": label,
            "label_source": label_source,
            "notes": notes,
            "result": "error",
            "reason_codes": ["data_source_unavailable", type(e).__name__],
        }


@router.get("/trades/{trade_id}/labels")
def get_trade_labels(
    trade_id: str,
    db: Session = Depends(get_db),
    _admin=Depends(require_tenant_admin),
):
    """List all review labels for a trade."""
    try:
        from app.services.trade_reviewer import TradeReviewer

        rows = TradeReviewer.get_labels(db, trade_id)
        return {
            "trade_id": trade_id,
            "labels": [
                {
                    "id": str(r.id),
                    "label": r.label,
                    "label_source": r.label_source,
                    "confidence": float(r.confidence) if r.confidence is not None else None,
                    "notes": r.notes,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ],
        }
    except Exception as e:
        logger.exception("[get-labels] DB read failed: %s", e)
        return {"trade_id": trade_id, "labels": [], "reason_codes": ["data_source_unavailable", type(e).__name__]}


@router.get("/trades/{trade_id}/review")
def get_trade_review(
    trade_id: str,
    db: Session = Depends(get_db),
    _admin=Depends(require_tenant_admin),
):
    """Get trade review info including FeatureSnapshot and labels."""
    feature_snapshot = None
    labels = []
    mtf_guard_context = None
    attribution = None

    # Load FeatureSnapshot
    try:
        from app.services.feature_snapshot_service import FeatureSnapshotService

        fs_svc = FeatureSnapshotService(db)
        fs = fs_svc.get_by_trade(trade_id)
        if fs:
            feature_snapshot = {
                "id": str(fs.id),
                "snapshot_at": fs.snapshot_at.isoformat() if fs.snapshot_at else None,
                "symbol": fs.symbol,
                "exchange": fs.exchange,
                "timeframe": fs.timeframe,
                "features": fs.technical_features,
                "structure_context": fs.structure_context,
                "ai_context": fs.ai_context,
                "risk_context": fs.risk_context,
                "liquidity_context": fs.liquidity_context,
            }
            mtf_guard_context = fs.mtf_guard_context
    except Exception as e:
        logger.debug("[trade-review] FeatureSnapshot lookup failed: %s", e)

    # Load labels
    try:
        from app.services.trade_reviewer import TradeReviewer

        rows = TradeReviewer.get_labels(db, trade_id)
        labels = [
            {
                "id": str(r.id),
                "label": r.label,
                "label_source": r.label_source,
                "confidence": float(r.confidence) if r.confidence is not None else None,
                "notes": r.notes,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    except Exception as e:
        logger.debug("[trade-review] label lookup failed: %s", e)

    # Load attribution
    try:
        from app.domain.growth import OrderAttribution
        attr = (
            db.query(OrderAttribution)
            .filter(OrderAttribution.execution_order_id == uuid.UUID(trade_id))
            .first()
        )
        if attr:
            attribution = {
                "id": str(attr.id),
                "rule_path": attr.rule_path,
                "attribution_confidence": attr.attribution_confidence,
            }
    except Exception:
        pass  # attribution is optional

    return {
        "trade_id": trade_id,
        "feature_snapshot": feature_snapshot,
        "labels": labels,
        "mtf_guard_context": mtf_guard_context,
        "attribution": attribution,
    }
