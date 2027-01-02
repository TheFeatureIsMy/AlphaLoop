"""Tests for Crypto leverage, US stock margin modes, and Hotspots AI news timeline digest."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.services.hotspots_service import HotspotsService
from app.services.providers.categories.cex.paper import PaperBrokerService


@pytest.mark.asyncio
async def test_paper_order_crypto_leverage_and_liquidation(session):
    svc = PaperBrokerService()
    with patch("app.services.providers.categories.cex.paper.market_data_bus.get_quote", new=AsyncMock(return_value={"price": 200.0})):
        res = await svc.place_paper_order(
            session,
            tenant_id=1,
            symbol="SOL/USDT",
            side="buy",
            qty=10.0,
            order_type="market",
            stop_loss=190.0,
            take_profit=230.0,
            leverage=5.0,
            margin_mode="isolated",
        )
    assert res["status"] == "filled"
    assert res["leverage"] == 5.0
    assert res["margin_mode"] == "isolated"
    # Market buy includes 5bps adverse execution slippage (200.0 -> 200.10)
    assert res["fill_price"] == pytest.approx(200.1, rel=1e-6)
    assert res["notional_usd"] == pytest.approx(2001.0, rel=1e-4)
    assert res["required_margin"] == pytest.approx(400.2, rel=1e-4)
    assert res["est_liquidation_price"] == pytest.approx(164.082, rel=1e-4)

    acct = await svc.get_account_summary(session, tenant_id=1)
    assert acct["margin_buying_power_2x"] == pytest.approx(acct["buying_power"] * 2.0, rel=1e-4)
    assert acct["day_trade_buying_power_4x"] == pytest.approx(acct["buying_power"] * 4.0, rel=1e-4)


@pytest.mark.asyncio
async def test_paper_order_us_stock_reg_t_and_day_trade_margin(session):
    svc = PaperBrokerService()
    with patch("app.services.providers.categories.cex.paper.market_data_bus.get_quote", new=AsyncMock(return_value={"price": 140.0})):
        res_2x = await svc.place_paper_order(
            session,
            tenant_id=2,
            symbol="NVDA",
            side="buy",
            qty=20.0,
            order_type="market",
            leverage=4.0,  # capped at 2.0 by reg_t_2x
            margin_mode="reg_t_2x",
        )
        res_4x = await svc.place_paper_order(
            session,
            tenant_id=2,
            symbol="AAPL",
            side="buy",
            qty=10.0,
            order_type="market",
            margin_mode="day_trade_4x",
        )
    assert res_2x["leverage"] == 2.0
    assert res_2x["margin_mode"] == "reg_t_2x"
    assert res_2x["required_margin"] == pytest.approx(1400.7, rel=1e-4)

    assert res_4x["leverage"] == 4.0
    assert res_4x["margin_mode"] == "day_trade_4x"
    assert res_4x["required_margin"] == pytest.approx(350.18, rel=1e-3)


@pytest.mark.asyncio
async def test_hotspots_ai_digest_builds_chronological_timeline():
    svc = HotspotsService()
    fake_feed = {
        "items": [
            {
                "id": "1",
                "source": "cryptopanic",
                "author": "CoinDesk",
                "title": "SOL whale accumulation surges as ETF inflow accelerates",
                "url": "https://example.com/1",
                "published_at": "2026-12-29T12:00:00+00:00",
                "tickers": ["SOL"],
                "sentiment_score": 0.72,
                "sentiment_label": "positive",
                "heat_score": 88.0,
            },
            {
                "id": "2",
                "source": "cls_cn",
                "author": "财联社",
                "title": "A股宁德时代排产预期上调，新能源板块放量突破",
                "url": "https://example.com/2",
                "published_at": "2026-12-29T13:10:00+00:00",
                "tickers": [],
                "sentiment_score": 0.55,
                "sentiment_label": "positive",
                "heat_score": 82.0,
            },
            {
                "id": "3",
                "source": "cryptocompare_news",
                "author": "Bloomberg",
                "title": "NVDA CoWoS capacity guidance raised by 12 percent",
                "url": "https://example.com/3",
                "published_at": "2026-12-29T12:45:00+00:00",
                "tickers": ["NVDA"],
                "sentiment_score": 0.61,
                "sentiment_label": "positive",
                "heat_score": 85.0,
            },
        ],
        "total": 3,
        "active_sources": ["cryptopanic", "cls_cn"],
        "state": "healthy",
        "fetched_at": "2026-12-29T13:15:00+00:00",
    }
    with patch.object(svc, "get_feed", new=AsyncMock(return_value=fake_feed)):
        out = await svc.get_ai_digest(None, None, limit=10)

    assert out["total"] == 3
    # Chronological newest-first
    assert [it["id"] for it in out["timeline"]] == ["2", "3", "1"]
    assert out["timeline"][0]["market"] == "a_share"
    assert out["timeline"][1]["market"] == "us_stock"
    assert out["timeline"][2]["market"] == "crypto"
    assert all(it["ai_takeaway"] for it in out["timeline"])
    assert out["digest"]["market_tone"] == "bullish"
    assert len(out["digest"]["bullets"]) == 3


@pytest.mark.asyncio
async def test_hotspots_digest_orders_mixed_timestamp_shapes_by_instant():
    """The wire must be ordered by publish instant, not by how each feed spells the time."""
    svc = HotspotsService()
    fake_feed = {
        "items": [
            {
                "id": "iso",
                "source": "cryptopanic",
                "title": "Spot ETF flows stay flat",
                "published_at": "2026-12-29T12:00:00Z",
                "tickers": ["BTC"],
                "sentiment_label": "neutral",
                "heat_score": 60.0,
            },
            {
                "id": "rfc822",
                "source": "crypto_rss",
                "title": "Miner reserves fall for a third week",
                # RFC-822 sorts above every ISO string lexicographically, so it would top the wire.
                "published_at": "Tue, 29 Dec 2026 13:00:00 GMT",
                "tickers": ["BTC"],
                "sentiment_label": "neutral",
                "heat_score": 61.0,
            },
            {
                "id": "epoch",
                "source": "cryptocompare_news",
                "title": "Exchange outflows hit a monthly high",
                # 2026-12-29T13:30:00Z, the newest item — yet a numeric string sorts below both.
                "published_at": "1798551000",
                "tickers": ["BTC"],
                "sentiment_label": "neutral",
                "heat_score": 62.0,
            },
            {
                "id": "undated",
                "source": "cls_cn",
                "title": "A股盘中异动",
                "published_at": "",
                "tickers": [],
                "sentiment_label": "neutral",
                "heat_score": 63.0,
            },
        ],
        "total": 4,
        "active_sources": ["cryptopanic", "crypto_rss", "cryptocompare_news", "cls_cn"],
        "state": "healthy",
        "fetched_at": "2026-12-29T13:35:00+00:00",
    }
    with patch.object(svc, "get_feed", new=AsyncMock(return_value=fake_feed)):
        out = await svc.get_ai_digest(None, None, limit=10)

    assert [it["id"] for it in out["timeline"]] == ["epoch", "rfc822", "iso", "undated"]
