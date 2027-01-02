"""Alert-engine and quote-bus honesty: an unknown 24h change must never be evaluated as 0.0.

Before: `market_data_bus.get_quote` coerced a missing 24h statistic to `0.0`, and
`AlertEngineService.evaluate_rule` read it with `or 0.0`. A "跌幅超过 1%" rule then
fired on a fabricated observation and dispatched a notification stating `当前观测值：0.0`.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.models.v3_execution import PriceAlertRule
from app.services.alert_engine_service import AlertEngineService
from app.services.market_data_bus import SharedMarketDataBus


def _quote(change: float | None) -> dict:
    return {
        "symbol": "BTC/USDT",
        "price": 50_000.0,
        "change_pct_24h": change,
        "rsi_14": None,
        "source": "ticker_cache",
    }


def _rule(condition_type: str, threshold: float) -> PriceAlertRule:
    return PriceAlertRule(
        tenant_id=1,
        symbol="BTC/USDT",
        condition_type=condition_type,
        threshold=threshold,
        channels=["inbox"],
        enabled=True,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("condition_type,threshold", [
    ("change_pct_below", 1.0),   # 0.0 <= 1.0 would have fired
    ("change_pct_above", -1.0),  # 0.0 >= -1.0 would have fired
])
async def test_change_pct_rule_refuses_an_unknown_change(session, condition_type, threshold):
    rule = _rule(condition_type, threshold)
    session.add(rule)
    session.flush()

    engine = AlertEngineService()
    with (
        patch(
            "app.services.alert_engine_service.market_data_bus.get_quote",
            new=AsyncMock(return_value=_quote(None)),
        ),
        patch.object(AlertEngineService, "_dispatch", new=AsyncMock(return_value=[])) as mock_dispatch,
    ):
        res = await engine.evaluate_rule(session, rule)

    assert res["triggered"] is False
    assert res["reason"] == "change_pct_unavailable"
    assert mock_dispatch.await_count == 0
    assert rule.last_triggered_at is None
    assert int(rule.trigger_count or 0) == 0


@pytest.mark.asyncio
async def test_change_pct_rule_still_fires_on_a_measured_change(session):
    rule = _rule("change_pct_below", 1.0)
    session.add(rule)
    session.flush()

    engine = AlertEngineService()
    with (
        patch(
            "app.services.alert_engine_service.market_data_bus.get_quote",
            new=AsyncMock(return_value=_quote(-3.5)),
        ),
        patch.object(AlertEngineService, "_dispatch", new=AsyncMock(return_value=[])) as mock_dispatch,
    ):
        res = await engine.evaluate_rule(session, rule)

    assert res["triggered"] is True
    assert res["observed"] == -3.5
    assert mock_dispatch.await_count == 1


@pytest.mark.asyncio
async def test_get_quote_reports_unknown_change_for_a_price_only_record():
    from app.services.providers.realtime.ticker_cache import ticker_cache

    saved = dict(ticker_cache._data)
    try:
        ticker_cache.set_price("SOL/USDT", 180.0, ts=1733000000000)
        quote = await SharedMarketDataBus().get_quote("SOL/USDT")
    finally:
        ticker_cache._data = saved

    assert quote is not None
    assert quote["price"] == 180.0
    assert quote["source"] == "ticker_cache"
    assert quote["change_pct_24h"] is None


@pytest.mark.asyncio
async def test_get_quote_reports_unknown_change_for_a_single_bar():
    bus = SharedMarketDataBus()
    with patch.object(bus, "get_candles", new=AsyncMock(return_value=[{"close": 100.0}])):
        quote = await bus.get_quote("NOPE/USDT")

    assert quote is not None
    assert quote["source"] == "candles_1d"
    assert quote["price"] == 100.0
    assert quote["change_pct_24h"] is None


@pytest.mark.asyncio
async def test_get_quote_computes_a_real_change_from_two_bars():
    bus = SharedMarketDataBus()
    with patch.object(
        bus,
        "get_candles",
        new=AsyncMock(return_value=[{"close": 100.0}, {"close": 110.0}]),
    ):
        quote = await bus.get_quote("NOPE2/USDT")

    assert quote is not None
    assert quote["change_pct_24h"] == 10.0


@pytest.mark.asyncio
async def test_drawdown_rule_ignores_a_snapshot_with_a_failed_broker_read(session):
    """A snapshot taken during a broker outage stores a placeholder balance, so its
    drawdown is an artefact of the outage and must not fire a drawdown alert."""
    from datetime import datetime, timedelta, timezone

    from app.models.v3_execution import PortfolioEquitySnapshot

    now = datetime.now(timezone.utc)
    session.add(
        PortfolioEquitySnapshot(
            tenant_id=1,
            snapshot_date=(now - timedelta(days=1)).strftime("%Y-%m-%d"),
            total_equity_usd=1_000.0,
            paper_equity_usd=1_000.0,
            broker_equity_usd=0.0,
            daily_pnl_usd=0.0,
            daily_return_pct=0.0,
            drawdown_pct=-2.0,
            breakdown_json={"paper": 1_000.0},
        )
    )
    session.add(
        PortfolioEquitySnapshot(
            tenant_id=1,
            snapshot_date=now.strftime("%Y-%m-%d"),
            total_equity_usd=500.0,
            paper_equity_usd=500.0,
            broker_equity_usd=0.0,
            daily_pnl_usd=-500.0,
            daily_return_pct=-50.0,
            drawdown_pct=-50.0,
            breakdown_json={"paper": 500.0, "_broker_unmeasured": 1.0},
        )
    )
    rule = _rule("drawdown_above", 10.0)
    session.add(rule)
    session.flush()

    engine = AlertEngineService()
    with patch.object(AlertEngineService, "_dispatch", new=AsyncMock(return_value=[])) as mock_dispatch:
        res = await engine.evaluate_rule(session, rule)

    assert res["triggered"] is False
    assert mock_dispatch.await_count == 0
