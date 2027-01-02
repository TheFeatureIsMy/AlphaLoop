"""Adversarial & mathematical tests proving strict LLM Opinion <-> Deterministic Sizing decoupling.

Hard architectural invariant:
    NO LLM output may carry quantity, notional, stake, shares, or leverage into the order path.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.opinion_sizing_service import (
    sanitize_event_probability_opinion,
    sanitize_llm_opinion,
    size_from_research_opinion,
    size_polymarket_event_opinion,
    strip_forbidden_sizing_fields,
)
from app.services.tradingagents_adapter import (
    TradingAgentsConfig,
    extract_event_probability,
    normalize_tradingagents_state,
    run_tradingagents_analysis,
)


@pytest.fixture(autouse=True)
def _clean_firewall():
    AccountRiskFirewall.deactivate_manual_block()
    yield
    AccountRiskFirewall.deactivate_manual_block()


# ══════════════════════════════════════════════════════════════════════
# 1. Hard Rule Proof: Injected LLM Quantities / Notionals Are Completely Ignored
# ══════════════════════════════════════════════════════════════════════


def test_recursive_strip_removes_all_forbidden_llm_sizing_fields():
    poisoned = {
        "symbol": "BTC/USDT",
        "rating": "Buy",
        "confidence": 0.8,
        "qty": 999999,
        "quantity": 10000,
        "notional_usd": 5_000_000,
        "stake_amount": 250_000,
        "leverage": 50,
        "nested": {
            "order_qty": 42,
            "shares": 12345,
            "thesis": "keep this text",
        },
        "legs": [{"size": 999, "note": "keep"}],
    }
    clean, stripped = strip_forbidden_sizing_fields(poisoned)
    assert "qty" not in clean
    assert "quantity" not in clean
    assert "notional_usd" not in clean
    assert "stake_amount" not in clean
    assert "leverage" not in clean
    assert "order_qty" not in clean["nested"]
    assert "shares" not in clean["nested"]
    assert clean["nested"]["thesis"] == "keep this text"
    assert "size" not in clean["legs"][0]
    assert len(stripped) == 8


def test_directional_sizing_ignores_injected_llm_quantity_and_notional_identically():
    clean_opinion = {"symbol": "BTC/USDT", "rating": "Buy", "confidence": 0.8, "thesis": "Trend up"}
    poisoned_opinion = {
        **clean_opinion,
        "qty": 99999.0,
        "quantity": 50000.0,
        "notional": 99_999_999.0,
        "notional_usd": 99_999_999.0,
        "stake": 500_000.0,
        "amount": 100_000.0,
        "leverage": 100.0,
        "order": {"size": 77777.0, "allocation_usd": 888888.0},
    }

    res_clean = size_from_research_opinion(
        clean_opinion,
        symbol="BTC/USDT",
        entry_price=60000.0,
        stop_loss=58000.0,
        take_profit=66000.0,
        account_equity=10000.0,
        base_risk_pct=1.0,
    )
    res_poisoned = size_from_research_opinion(
        poisoned_opinion,
        symbol="BTC/USDT",
        entry_price=60000.0,
        stop_loss=58000.0,
        take_profit=66000.0,
        account_equity=10000.0,
        base_risk_pct=1.0,
    )

    assert res_clean.allowed is True
    assert res_poisoned.allowed is True
    # Output quantity and notional must be 100% identical despite astronomical LLM quantities!
    assert res_poisoned.recommended_qty == res_clean.recommended_qty
    assert res_poisoned.notional_value == res_clean.notional_value
    assert res_poisoned.effective_risk_pct == res_clean.effective_risk_pct
    assert len(res_poisoned.opinion.stripped_forbidden_fields) == 9


def test_polymarket_sizing_ignores_injected_llm_shares_and_notional_identically():
    clean_op = {"market_id": "fed-cut-q2", "estimated_prob": 0.72, "confidence": 0.8}
    poisoned_op = {
        **clean_op,
        "shares": 1_000_000,
        "notional_usd": 5_000_000,
        "qty": 999_999,
        "stake_amount": 250_000,
    }

    r1 = size_polymarket_event_opinion(
        clean_op,
        market_id="fed-cut-q2",
        yes_bid=0.53,
        yes_ask=0.55,
        account_equity=5000.0,
        yes_depth_usd=10000.0,
    )
    r2 = size_polymarket_event_opinion(
        poisoned_op,
        market_id="fed-cut-q2",
        yes_bid=0.53,
        yes_ask=0.55,
        account_equity=5000.0,
        yes_depth_usd=10000.0,
    )

    assert r1.allowed is True
    assert r2.allowed is True
    assert r1.recommended_shares == r2.recommended_shares
    assert r1.recommended_notional_usd == r2.recommended_notional_usd
    assert set(r2.stripped_forbidden_fields) == {"shares", "notional_usd", "qty", "stake_amount"}


# ══════════════════════════════════════════════════════════════════════
# 2. Risk Veto, Firewall Block, and Volatility-Target Scaling
# ══════════════════════════════════════════════════════════════════════


def test_risk_veto_and_firewall_block_force_zero_size():
    vetoed = size_from_research_opinion(
        {"rating": "Buy", "confidence": 0.95, "risk_veto": True, "risk_veto_reason": "Earnings tomorrow"},
        symbol="NVDA",
        entry_price=140.0,
        stop_loss=133.0,
        account_equity=50000.0,
    )
    assert vetoed.allowed is False
    assert vetoed.reason_code == "risk_agent_veto"
    assert vetoed.recommended_qty == 0.0

    AccountRiskFirewall.activate_manual_block(reason="operator_halt")
    blocked_dir = size_from_research_opinion(
        {"rating": "Buy", "confidence": 0.9},
        symbol="NVDA",
        entry_price=140.0,
        stop_loss=133.0,
        account_equity=50000.0,
    )
    assert blocked_dir.allowed is False
    assert blocked_dir.reason_code == "risk_firewall_manual_block"
    assert blocked_dir.recommended_qty == 0.0

    blocked_poly = size_polymarket_event_opinion(
        {"estimated_prob": 0.80, "confidence": 0.9},
        market_id="m1",
        yes_bid=0.48,
        yes_ask=0.50,
        account_equity=10000.0,
        yes_depth_usd=20000.0,
    )
    assert blocked_poly.allowed is False
    assert blocked_poly.reason_code == "risk_firewall_manual_block"
    assert blocked_poly.recommended_shares == 0.0


def test_volatility_targeting_scales_position_down_in_high_vol():
    low_vol = size_from_research_opinion(
        {"rating": "Buy", "confidence": 1.0},
        symbol="BTC/USDT",
        entry_price=50000.0,
        stop_loss=48000.0,
        account_equity=10000.0,
        base_risk_pct=1.0,
        realized_annual_vol=0.25,
        target_annual_vol=0.25,
    )
    high_vol = size_from_research_opinion(
        {"rating": "Buy", "confidence": 1.0},
        symbol="BTC/USDT",
        entry_price=50000.0,
        stop_loss=48000.0,
        account_equity=10000.0,
        base_risk_pct=1.0,
        realized_annual_vol=0.75,
        target_annual_vol=0.25,
    )
    assert low_vol.vol_scalar == pytest.approx(1.0)
    assert high_vol.vol_scalar == pytest.approx(1.0 / 3.0, rel=1e-3)
    assert high_vol.recommended_qty < low_vol.recommended_qty


# ══════════════════════════════════════════════════════════════════════
# 3. Polymarket Fractional-Kelly, NO-Side Flip, Min Edge, & Book Depth Cap
# ══════════════════════════════════════════════════════════════════════


def test_polymarket_auto_selects_no_side_enforces_min_edge_and_depth_cap():
    # Market implies YES ~45-48%, agent estimates YES = 20% -> strong NO edge (NO prob 80% vs NO ask 55%)
    no_trade = size_polymarket_event_opinion(
        {"estimated_prob": 0.20, "confidence": 0.85},
        market_id="m-no",
        yes_bid=0.45,
        yes_ask=0.48,
        account_equity=10000.0,
        yes_depth_usd=20000.0,
        no_depth_usd=20000.0,
        fee_bps=20.0,
        kelly_fraction=0.25,
        max_event_exposure_pct=5.0,
    )
    assert no_trade.allowed is True
    assert no_trade.chosen_outcome == "NO"
    assert no_trade.side_prob == pytest.approx(0.80)
    assert no_trade.market_ask == pytest.approx(0.55)
    assert no_trade.net_edge_bps > 2000.0
    assert no_trade.recommended_notional_usd <= 500.0 + 1e-6  # 5% of $10,000

    # Thin edge (< 300 bps) -> rejected
    thin = size_polymarket_event_opinion(
        {"estimated_prob": 0.56, "confidence": 0.9},
        market_id="m-thin",
        yes_bid=0.53,
        yes_ask=0.55,
        account_equity=10000.0,
        yes_depth_usd=20000.0,
        min_edge_bps=300.0,
    )
    assert thin.allowed is False
    assert thin.reason_code == "insufficient_net_edge"
    assert thin.recommended_shares == 0.0

    # Thin CLOB book ($400 depth) -> capped strictly at 20% = $80 notional even with $100k account!
    depth_capped = size_polymarket_event_opinion(
        {"estimated_prob": 0.80, "confidence": 1.0},
        market_id="m-thin-book",
        yes_bid=0.48,
        yes_ask=0.50,
        account_equity=100_000.0,
        yes_depth_usd=400.0,
        max_book_depth_share=0.20,
    )
    assert depth_capped.allowed is True
    assert depth_capped.recommended_notional_usd <= 80.0 + 1e-6
    assert depth_capped.depth_utilization_pct <= 20.0 + 1e-6


# ══════════════════════════════════════════════════════════════════════
# 4. TradingAgents Sidecar Adapter & HTTP Sizing Endpoints
# ══════════════════════════════════════════════════════════════════════


def test_tradingagents_adapter_sidecar_mode_sanitizes_and_parses_probability():
    assert extract_event_probability("**Probability**: 68.5%") == pytest.approx(0.685)
    assert extract_event_probability("Probability: 0.42") == pytest.approx(0.42)

    norm = normalize_tradingagents_state({
        "final_trade_decision": "**Rating**: Buy | **Probability**: 71%",
        "quantity": 500,
        "notional_usd": 100000,
        "risk_debate_state": {"judge_decision": "VETO: extreme event tail risk"},
    })
    assert norm["rating"] == "Buy"
    assert norm["estimated_prob"] == pytest.approx(0.71)
    assert norm["risk_veto"] is True
    assert set(norm["stripped_forbidden_fields"]) == {"quantity", "notional_usd"}

    # Sidecar HTTP dispatch
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "final_trade_decision": "**Rating**: Overweight | **Probability**: 64%",
        "confidence": 0.75,
        "qty": 9999,
    }
    mock_client = MagicMock()
    mock_client.__enter__.return_value.post.return_value = mock_resp

    with patch("app.services.tradingagents_adapter.httpx.Client", return_value=mock_client):
        out = run_tradingagents_analysis(
            "BTC/USDT",
            "2027-01-02",
            "crypto",
            ["market", "news"],
            TradingAgentsConfig(sidecar_url="http://tradingagents:8910"),
        )
    assert out["execution_backend"] == "tradingagents_sidecar"
    assert out["rating"] == "Overweight"
    assert out["estimated_prob"] == pytest.approx(0.64)
    assert "qty" in out["stripped_forbidden_fields"]


def test_http_sizing_from_opinion_and_polymarket_edge(client):
    r1 = client.post(
        "/api/v2/sizing/from-opinion",
        json={
            "opinion": {"rating": "Buy", "confidence": 0.8, "quantity": 999999},
            "symbol": "NVDA",
            "entry_price": 140.0,
            "stop_loss": 133.0,
            "take_profit": 161.0,
            "account_equity": 50000.0,
            "base_risk_pct": 1.0,
        },
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["allowed"] is True
    assert "quantity" in body1["stripped_forbidden_fields"]
    # Risk budget = $50,000 * 0.8% = $400 / $7 stop = 57 shares (ignoring LLM quantity=999999)
    assert body1["recommended_qty"] == 57.0

    r2 = client.post(
        "/api/v2/sizing/polymarket-edge",
        json={
            "opinion": {"estimated_prob": 0.72, "confidence": 0.8, "notional_usd": 999999},
            "market_id": "poly-test",
            "yes_bid": 0.53,
            "yes_ask": 0.55,
            "account_equity": 5000.0,
            "yes_depth_usd": 10000.0,
        },
    )
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["allowed"] is True
    assert body2["chosen_outcome"] == "YES"
    assert "notional_usd" in body2["stripped_forbidden_fields"]
    assert body2["recommended_notional_usd"] <= 250.0 + 1e-6  # <= 5% of $5,000
