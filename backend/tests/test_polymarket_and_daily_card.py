"""Tests for P1 #4 (Polymarket Event-Edge Pipeline) & P1 #5 (Daily Decision Card)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from app.models.v3_execution import TradeJournalEntry
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.daily_decision_card_service import (
    build_daily_decision_card,
    get_daily_card_config,
    save_daily_card_config,
)
from app.services.order_ticket_notifier import SHANGHAI_TZ
from app.services.polymarket_edge_service import (
    fetch_active_polymarket_markets,
    normalize_gamma_market,
    scan_polymarket_edges,
    summarize_clob_book,
)
from app.services.workstation_schedulers import DailyOrderDigestScheduler


@pytest.fixture(autouse=True)
def _clean_firewall():
    AccountRiskFirewall.deactivate_manual_block()
    yield
    AccountRiskFirewall.deactivate_manual_block()


# ══════════════════════════════════════════════════════════════════════
# 1. Polymarket Normalization, CLOB Book & Fail-Honest Network Handling
# ══════════════════════════════════════════════════════════════════════


def test_gamma_normalization_and_clob_book_summary():
    norm = normalize_gamma_market({
        "conditionId": "0xAbC123",
        "slug": "fed-rate-cut",
        "question": "Will the Fed cut rates by June?",
        "outcomes": '["Yes", "No"]',
        "outcomePrices": '["0.54", "0.46"]',
        "clobTokenIds": '["tok-yes-1", "tok-no-1"]',
        "bestBid": 0.53,
        "bestAsk": 0.55,
        "liquidityNum": 85000.5,
        "volume24hr": 120000.0,
        "active": True,
        "closed": False,
    })
    assert norm is not None
    assert norm["market_id"] == "0xAbC123"
    assert norm["yes_token_id"] == "tok-yes-1"
    assert norm["yes_bid"] == 0.53
    assert norm["yes_ask"] == 0.55

    summary = summarize_clob_book({
        "bids": [{"price": "0.52", "size": "1000"}, {"price": "0.53", "size": "500"}],
        "asks": [{"price": "0.55", "size": "400"}, {"price": "0.56", "size": "1000"}],
    })
    assert summary["best_bid"] == 0.53
    assert summary["best_ask"] == 0.55
    assert summary["spread_bps"] == 200.0
    assert summary["ask_depth_usd"] == pytest.approx(0.55 * 400 + 0.56 * 1000, abs=0.01)


def test_polymarket_gamma_fetch_is_fail_honest_when_offline():
    with patch("app.services.polymarket_edge_service.httpx.AsyncClient.get", side_effect=OSError("offline")):
        res = asyncio.run(fetch_active_polymarket_markets())
    assert res["source_status"] == "unavailable"
    assert res["markets"] == []
    assert res["error"]


# ══════════════════════════════════════════════════════════════════════
# 2. Polymarket Edge Scanner, Portfolio Cap, & Paper Execution API
# ══════════════════════════════════════════════════════════════════════


def test_scan_polymarket_edges_ranks_strips_llm_sizes_and_caps_portfolio():
    candidates = [
        {
            "market_id": "m-small-edge",
            "question": "Small edge market",
            "yes_bid": 0.53,
            "yes_ask": 0.55,
            "yes_depth_usd": 20_000.0,
            "opinion": {"estimated_prob": 0.62, "confidence": 0.8, "quantity": 999999},
        },
        {
            "market_id": "m-big-edge",
            "question": "Big edge market",
            "yes_token_id": "0xBIGYES",
            "yes_bid": 0.43,
            "yes_ask": 0.45,
            "yes_depth_usd": 50_000.0,
            "opinion": {"estimated_prob": 0.72, "confidence": 0.9, "notional_usd": 500_000},
        },
        {
            "market_id": "m-no-edge",
            "question": "No edge market",
            "yes_bid": 0.49,
            "yes_ask": 0.51,
            "yes_depth_usd": 20_000.0,
            "opinion": {"estimated_prob": 0.52, "confidence": 0.9},
        },
    ]
    res = scan_polymarket_edges(
        candidates,
        account_equity=10_000.0,
        max_event_exposure_pct=5.0,
        max_total_portfolio_allocation_pct=7.0,  # $700 total cap across all events
    )
    assert res["actionable_count"] == 2
    assert res["rejected_count"] == 1
    # Ranked strictly by net edge descending -> m-big-edge first!
    assert res["actionable"][0]["market_id"] == "m-big-edge"
    assert res["actionable"][0]["nautilus_config"]["instrument_id"] == "0xBIGYES.POLYMARKET"
    assert "notional_usd" in res["actionable"][0]["stripped_forbidden_fields"]
    # Total allocated across both events cannot exceed portfolio cap ($700)
    assert res["total_proposed_notional_usd"] <= 700.0 + 0.01


def test_http_polymarket_scan_and_paper_execute_respects_firewall(client, session):
    payload = {
        "market_id": "0xFED-JUNE",
        "question": "Fed rate cut in June?",
        "opinion": {"estimated_prob": 0.74, "confidence": 0.85, "shares": 999999},
        "yes_bid": 0.52,
        "yes_ask": 0.54,
        "account_equity": 5000.0,
        "yes_depth_usd": 15000.0,
    }
    r_ok = client.post("/api/v2/polymarket/paper-execute", json=payload)
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["executed"] is True
    assert body["trade_ref"].startswith("polymarket_paper:")
    assert "shares" in body["sizing"]["stripped_forbidden_fields"]

    row = session.get(TradeJournalEntry, body["journal_entry_id"])
    assert row is not None
    assert row.market == "polymarket"
    assert row.account_mode == "paper"

    # Firewall manual block must reject paper-execute cleanly (422)
    AccountRiskFirewall.activate_manual_block(reason="halt")
    r_blocked = client.post("/api/v2/polymarket/paper-execute", json=payload)
    assert r_blocked.status_code == 422
    assert r_blocked.json()["detail"]["reason_code"] == "risk_firewall_manual_block"


# ══════════════════════════════════════════════════════════════════════
# 3. Daily Decision Card (Zero-Honesty, Watchlist Config, & 7-Day Unattended Run)
# ══════════════════════════════════════════════════════════════════════


def test_daily_decision_card_honesty_and_api_config_lifecycle(client, session):
    # Update watchlist config
    r_put = client.put(
        "/api/v2/daily-card/config",
        json={
            "enabled": True,
            "symbols": ["BTC/USDT", "NVDA"],
            "daily_time_utc8": "08:30",
            "push_channel": "telegram",
            "account_equity": 12000.0,
            "polymarket_candidates": [
                {
                    "market_id": "0xCPI",
                    "question": "US CPI below 2.5%?",
                    "yes_bid": 0.48,
                    "yes_ask": 0.50,
                    "yes_depth_usd": 10000.0,
                    "opinion": {"estimated_prob": 0.68, "confidence": 0.8},
                }
            ],
        },
    )
    assert r_put.status_code == 200
    assert r_put.json()["symbols"] == ["BTC/USDT", "NVDA"]

    # BTC returns a live quote; NVDA is offline (None) -> must report available=False, price=None!
    async def _fake_quote(sym: str):
        if sym == "BTC/USDT":
            return {"symbol": "BTC/USDT", "price": 95000.0, "change_pct_24h": 5.2, "rsi_14": 64.0}
        return None

    with patch("app.services.daily_decision_card_service.market_data_bus.get_quote", side_effect=_fake_quote):
        r_card = client.get("/api/v2/daily-card")
    assert r_card.status_code == 200
    card = r_card.json()
    by_sym = {w["symbol"]: w for w in card["watchlist"]}
    assert by_sym["BTC/USDT"]["available"] is True
    assert by_sym["BTC/USDT"]["action_tag"] == "BULL_MOMENTUM"
    assert by_sym["NVDA"]["available"] is False
    assert by_sym["NVDA"]["price"] is None
    assert card["polymarket_radar"]["actionable_count"] == 1
    assert "Polymarket" in card["markdown"]

    # Push endpoint dispatches to configured single channel ("telegram")
    with (
        patch("app.services.daily_decision_card_service.market_data_bus.get_quote", side_effect=_fake_quote),
        patch(
            "app.services.daily_decision_card_service.dispatch_notification",
            new=AsyncMock(return_value=[{"provider": "telegram", "ok": True}]),
        ) as mock_disp,
    ):
        r_push = client.post("/api/v2/daily-card/push", json={})
    assert r_push.status_code == 200
    assert r_push.json()["channels_requested"] == ["telegram"]
    mock_disp.assert_awaited_once()


def test_daily_decision_card_runs_7_consecutive_days_unattended_without_duplicates(session, test_engine):
    """Acceptance check: 7 consecutive UTC+8 days push exactly once per day (no dupes, no misses)."""
    from sqlalchemy.orm import sessionmaker

    save_daily_card_config(
        session,
        None,
        {
            "enabled": True,
            "symbols": ["BTC/USDT"],
            "daily_time_utc8": "08:30",
            "push_channel": "telegram",
        },
    )
    session.commit()

    SessionFactory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)
    sched = DailyOrderDigestScheduler(interval_s=60, session_factory=SessionFactory)
    dispatched_dates: list[str] = []

    async def _fake_dispatch(_db, _tid, *, title, **_kwargs):
        dispatched_dates.append(title)
        return [{"provider": "telegram", "ok": True}]

    async def _run_7_days():
        base_day = datetime(2027, 1, 2, 0, 0, tzinfo=SHANGHAI_TZ)
        with (
            patch("app.services.daily_decision_card_service.market_data_bus.get_quote", new=AsyncMock(return_value=None)),
            patch("app.services.daily_decision_card_service.dispatch_notification", side_effect=_fake_dispatch),
        ):
            for day_offset in range(7):
                day = base_day + timedelta(days=day_offset)
                # Tick before 08:30 -> must NOT send
                assert await sched.run_once_async(now_utc8=day.replace(hour=8, minute=15)) == 0
                # First tick at/after 08:30 -> MUST send once
                assert await sched.run_once_async(now_utc8=day.replace(hour=8, minute=31)) == 1
                # Subsequent tick same day -> must NOT duplicate
                assert await sched.run_once_async(now_utc8=day.replace(hour=12, minute=0)) == 0

    asyncio.run(_run_7_days())
    assert len(dispatched_dates) == 7
    assert len(set(dispatched_dates)) == 7


def test_http_polymarket_auto_scan_syncs_opportunities_to_daily_card(client, session):
    fake_feed = {
        "source_status": "live",
        "error": None,
        "total": 1,
        "markets": [
            {
                "market_id": "0xAUTO-POLY",
                "question": "Will BTC close above $120k this quarter?",
                "yes_token_id": "0xAUTO-YES",
                "no_token_id": "0xAUTO-NO",
                "yes_bid": 0.44,
                "yes_ask": 0.46,
                "liquidity_usd": 50_000.0,
                "volume_24h_usd": 200_000.0,
                "active": True,
            }
        ],
    }
    fake_book = {"best_bid": 0.45, "best_ask": 0.47, "bid_depth_usd": 8000.0, "ask_depth_usd": 9000.0, "spread_bps": 200.0}

    with (
        patch("app.services.polymarket_edge_service.fetch_active_polymarket_markets", new=AsyncMock(return_value=fake_feed)),
        patch("app.services.polymarket_edge_service.fetch_polymarket_clob_book", new=AsyncMock(return_value=fake_book)),
    ):
        r = client.post(
            "/api/v2/polymarket/auto-scan",
            json={
                "account_equity": 10_000.0,
                "sync_to_daily_card": True,
                "opinions_by_market_id": {
                    "0xAUTO-POLY": {"estimated_prob": 0.72, "confidence": 0.85, "quantity": 999999}
                },
            },
        )
    assert r.status_code == 200
    body = r.json()
    assert body["synced_to_daily_card"] is True
    assert body["scan"]["actionable_count"] == 1
    assert body["scan"]["actionable"][0]["market_id"] == "0xAUTO-POLY"
    assert "quantity" in body["scan"]["actionable"][0]["stripped_forbidden_fields"]

    # Confirm Daily Decision Card config now carries the synced Polymarket candidate
    cfg = get_daily_card_config(session, tenant_id=None)
    assert len(cfg["polymarket_candidates"]) == 1
    assert cfg["polymarket_candidates"][0]["market_id"] == "0xAUTO-POLY"
