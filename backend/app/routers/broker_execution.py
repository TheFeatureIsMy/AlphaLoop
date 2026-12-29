"""Unified Stock & Multi-Asset Broker Execution API (/api/v2/brokers)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.deps import get_current_tenant_id, parse_tenant_int, require_trader_role
from app.security.secret_redactor import redact_secrets
from app.services.broker_execution_service import (
    BrokerExecutionService,
    BrokerNotConfiguredError,
    BrokerRiskBlockedError,
)

from app.services.order_ticket_notifier import (
    build_market_execution_matrix,
    get_signal_push_config,
    list_configured_notification_channels,
    save_signal_push_config,
    send_daily_order_digest,
)

router = APIRouter(prefix="/api/v2/brokers", tags=["brokers"])


class BrokerOrderRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["buy", "sell"]
    qty: float = Field(gt=0)
    order_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(default=None, gt=0)
    time_in_force: Literal["day", "gtc", "ioc", "fok", "post_only"] = "day"
    provider_name: str | None = Field(default=None, max_length=32)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    td_mode: Literal["cash", "cross", "isolated"] | None = None
    pos_side: Literal["long", "short", "net"] | None = None
    tgt_ccy: Literal["base_ccy", "quote_ccy"] | None = None
    reduce_only: bool = False
    leverage: float | None = Field(default=None, ge=1.0, le=50.0)
    margin_mode: Literal["cash", "cross", "isolated", "reg_t_2x", "day_trade_4x"] | None = None


class SignalPushConfigUpdate(BaseModel):
    enabled: bool | None = None
    mode: Literal["instant", "daily", "instant_and_daily", "off"] | None = None
    daily_time_utc8: str | None = Field(default=None, max_length=8)
    channels: list[str] | None = None
    markets: list[str] | None = None
    only_when_no_auto_broker: bool | None = None
    default_order_amount_cny: float | None = Field(default=None, ge=1000, le=10_000_000)
    default_order_amount_usd: float | None = Field(default=None, ge=50, le=5_000_000)


class SendDigestRequest(BaseModel):
    hours: int = Field(default=24, ge=1, le=168)
    channels: list[str] | None = None


@router.get("/status")
async def get_broker_status(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    status = await BrokerExecutionService().get_status(db, tenant_id=tenant_id)
    status["market_capabilities"] = build_market_execution_matrix(db, tenant_id=tenant_id)
    status["signal_push"] = get_signal_push_config(db, tenant_id=tenant_id)
    status["notification_channels"] = list_configured_notification_channels(db, tenant_id=tenant_id)
    return status


@router.get("/signal-push/config")
def get_signal_push_settings(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    return {
        "config": get_signal_push_config(db, tenant_id=tenant_id),
        "notification_channels": list_configured_notification_channels(db, tenant_id=tenant_id),
        "market_capabilities": build_market_execution_matrix(db, tenant_id=tenant_id),
    }


@router.put("/signal-push/config")
def update_signal_push_settings(
    body: SignalPushConfigUpdate,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    updated = save_signal_push_config(
        db,
        tenant_id,
        body.model_dump(exclude_none=True),
        updated_by="web",
    )
    db.commit()
    return {
        "config": updated,
        "notification_channels": list_configured_notification_channels(db, tenant_id=tenant_id),
        "market_capabilities": build_market_execution_matrix(db, tenant_id=tenant_id),
    }


@router.post("/signal-push/send-digest")
async def trigger_signal_push_digest(
    body: SendDigestRequest | None = None,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    req = body or SendDigestRequest()
    result = await send_daily_order_digest(
        db,
        tenant_id=tenant_id,
        hours=req.hours,
        channels=req.channels,
        mark_sent=False,
    )
    db.commit()
    return result


@router.get("/overview")
async def get_broker_overview(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    return await BrokerExecutionService().get_overview(db, tenant_id=tenant_id)


@router.post("/orders")
async def submit_broker_order(
    body: BrokerOrderRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    if (body.provider_name or "").strip().lower() == "paper":
        from app.services.providers.categories.cex.paper import PaperBrokerService

        try:
            res = await PaperBrokerService().place_paper_order(
                db,
                tenant_id=tenant_id,
                symbol=body.symbol,
                side=body.side,
                qty=body.qty,
                order_type=body.order_type,
                limit_price=body.limit_price,
                stop_loss=body.stop_loss,
                take_profit=body.take_profit,
                reduce_only=body.reduce_only,
                leverage=body.leverage,
                margin_mode=body.margin_mode,
            )
            db.commit()
            return res
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    svc = BrokerExecutionService()
    try:
        return await svc.place_order(
            db,
            tenant_id=tenant_id,
            symbol=body.symbol,
            side=body.side,
            qty=body.qty,
            order_type=body.order_type,
            limit_price=body.limit_price,
            time_in_force=body.time_in_force,
            provider_name=body.provider_name,
            td_mode=body.td_mode,
            pos_side=body.pos_side,
            tgt_ccy=body.tgt_ccy,
            reduce_only=body.reduce_only,
            stop_loss=body.stop_loss,
            take_profit=body.take_profit,
            leverage=body.leverage,
            margin_mode=body.margin_mode,
        )
    except BrokerRiskBlockedError as exc:
        raise HTTPException(status_code=423, detail=redact_secrets(str(exc)))
    except BrokerNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=redact_secrets(str(exc)))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=redact_secrets(str(exc))[:240])


@router.delete("/orders/{provider_name}/{order_id}")
async def cancel_broker_order(
    provider_name: str,
    order_id: str,
    symbol: str | None = None,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = parse_tenant_int(tenant_raw)
    if provider_name.strip().lower() == "paper":
        from app.services.providers.categories.cex.paper import PaperBrokerService

        try:
            res = await PaperBrokerService().cancel_paper_order(
                db,
                tenant_id=tenant_id,
                order_id=order_id,
            )
            db.commit()
            return res
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    svc = BrokerExecutionService()
    try:
        return await svc.cancel_order(
            db,
            tenant_id=tenant_id,
            provider_name=provider_name,
            order_id=order_id,
            symbol=symbol,
        )
    except BrokerNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=redact_secrets(str(exc)))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=redact_secrets(str(exc))[:240])
