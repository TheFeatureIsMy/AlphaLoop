"""Tests for Bark (iOS APNs) notification provider and real-time trade/SL/TP/liquidation push hooks."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.domain.paper_signal import PaperSignalPosition
from app.domain.signal import SignalIdentity
from app.models.v3_execution import PriceAlertRule, StrategyDeployment
from app.services.alert_engine_service import AlertEngineService
from app.services.live_dsl_runner import LiveDSLStrategyRunner
from app.services.paper_signal_service import PaperSignalService
from app.services.providers.base import ProviderCategory
from app.services.providers.categories import register_all
from app.services.providers.categories.notification.bark import (
    BarkProvider,
    build_bark_payload,
    parse_bark_endpoint,
)
from app.services.providers.registry import registry


def test_parse_bark_endpoint_and_payload():
    push_url, key = parse_bark_endpoint("https://api.day.app/AbCdEf123456/")
    assert push_url == "https://api.day.app/push"
    assert key == "AbCdEf123456"

    push_url2, key2 = parse_bark_endpoint("https://bark.example.com/custom/push")
    assert push_url2 == "https://bark.example.com/custom/push"
    assert key2 == ""

    with pytest.raises(ValueError):
        parse_bark_endpoint("not-a-url")

    payload = build_bark_payload(
        device_key="AbCdEf123456",
        title="🚀 策略开多 · BTC/USDT",
        body="成交 95000",
        url="alphaloop://strategies",
        group="AlphaLoop-Trade",
        sound="minuet",
        level="timeSensitive",
    )
    assert payload["device_key"] == "AbCdEf123456"
    assert payload["level"] == "timeSensitive"
    assert payload["url"] == "alphaloop://strategies"
    assert payload["group"] == "AlphaLoop-Trade"


def test_bark_provider_registered_and_masks_config():
    register_all()
    adapter = registry.get(ProviderCategory.NOTIFICATION, "bark")
    assert isinstance(adapter, BarkProvider)
    masked = adapter.mask_config({"bark_url": "https://api.day.app/secret", "group": "AlphaLoop"})
    assert masked["bark_url"] == "***"
    assert masked["group"] == "AlphaLoop"


@pytest.mark.asyncio
async def test_live_dsl_runner_execute_order_emits_trade_notification(session):
    dep = StrategyDeployment(
        tenant_id=1,
        name="APEX Test",
        symbols=["SOL/USDT"],
        timeframe="4h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=1000.0,
    )
    session.add(dep)
    session.flush()

    runner = LiveDSLStrategyRunner()
    with (
        patch(
            "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
            new=AsyncMock(return_value={"price": 200.0}),
        ),
        patch(
            "app.services.notification_dispatcher.notify_trade_event",
            new=AsyncMock(return_value=[{"provider": "bark", "ok": True}]),
        ) as mock_notify,
    ):
        res = await runner._execute_order(
            session,
            deployment=dep,
            symbol="SOL/USDT",
            side="buy",
            qty=1.0,
            price=200.0,
            stop_loss=185.0,
            take_profit=250.0,
            reduce_only=False,
            leverage=1.5,
            margin_mode="isolated",
        )
    assert res["status"] == "filled"
    assert mock_notify.await_count == 1
    kwargs = mock_notify.await_args.kwargs
    assert "策略开多" in kwargs["title"]
    assert "SOL/USDT" in kwargs["title"]
    assert kwargs["deep_link"] == "alphaloop://strategies"


def test_paper_mtm_auto_close_calls_sync_push_hook(session):
    ident = SignalIdentity()
    session.add(ident)
    session.flush()
    pos = PaperSignalPosition(
        tenant_id=1,
        signal_id=ident.id,
        symbol="PEPE/USDT",
        source_type="deployment:1",
        side="long",
        entry_price=100.0,
        current_price=100.0,
        stop_loss=None,
        take_profit=150.0,
        size_usdt=1000.0,
        status="open",
    )
    session.add(pos)
    session.flush()

    svc = PaperSignalService(session)
    with patch("app.services.notification_dispatcher.notify_trade_event_sync") as mock_sync:
        svc.mark_to_market(pos, 85.0, bar_high=95.0, bar_low=81.0, leverage=5.0)
    assert pos.status == "closed"
    assert pos.exit_reason == "liquidation"
    assert mock_sync.call_count == 1
    kwargs = mock_sync.call_args.kwargs
    assert "逐仓强平" in kwargs["title"]
    assert kwargs["level"] == "critical"
    assert kwargs["ws_channel"] == "risk_alert"


@pytest.mark.asyncio
async def test_price_alert_dispatches_bark_channel_and_ws_broadcast(session):
    rule = PriceAlertRule(
        tenant_id=1,
        symbol="BTC/USDT",
        condition_type="price_above",
        threshold=90000.0,
        channels=["inbox", "bark"],
        enabled=True,
        note="突破预警",
    )
    session.add(rule)
    session.flush()

    engine = AlertEngineService()
    with (
        patch(
            "app.services.alert_engine_service.market_data_bus.get_quote",
            new=AsyncMock(return_value={"price": 91000.0}),
        ),
        patch(
            "app.services.notification_dispatcher.resolve_bark_url_for_tenant",
            return_value=("https://api.day.app/TestDeviceKey", {"group": "AlphaLoop"}),
        ),
        patch.object(
            BarkProvider,
            "send_message",
            new=AsyncMock(return_value=(True, 42, None)),
        ) as mock_bark,
        patch(
            "app.routers.websocket.manager.broadcast",
            new=AsyncMock(),
        ) as mock_ws,
    ):
        res = await engine.evaluate_rule(session, rule)

    assert res["triggered"] is True
    assert mock_bark.await_count == 1
    assert any(d["channel"] == "bark" and d["ok"] is True for d in res["deliveries"])
    assert mock_ws.await_count == 1
    assert mock_ws.await_args.args[0] == "price_alert"
