"""Comprehensive unit & integration tests for AlphaLoop V3 unified platform engines."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.backtest_robustness_service import export_dsl_to_python, run_robustness_suite
from app.services.position_sizer import compute_position_size

client = TestClient(app)


# ── 1. R-Multiple Position Sizer ─────────────────────────────────────

def test_position_sizer_crypto_and_liquidation():
    res = compute_position_size(
        symbol="BTC/USDT",
        side="buy",
        entry_price=60000.0,
        stop_loss=58000.0,
        take_profit=66000.0,
        account_equity=10000.0,
        risk_pct=1.0,
        leverage=5.0,
        max_position_pct=40.0,
    )
    assert res.market == "crypto"
    assert res.risk_budget == 100.0
    assert res.recommended_qty == 0.05
    assert res.reward_risk_ratio == 3.0
    assert res.est_liquidation_price is not None
    assert res.est_liquidation_price < res.stop_loss


def test_position_sizer_a_share_100_lot_rounding():
    res = compute_position_size(
        symbol="600519.SH",
        side="buy",
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=115.0,
        account_equity=200000.0,
        risk_pct=1.0,  # 2000 CNY risk / 5 = 400 shares
        max_position_pct=50.0,
    )
    assert res.market == "a_share"
    assert res.recommended_qty == 400.0
    assert res.recommended_qty % 100 == 0
    assert res.reward_risk_ratio == 3.0


def test_position_sizer_rejects_invalid_stop_direction():
    with pytest.raises(ValueError, match="止损价"):
        compute_position_size(
            symbol="NVDA",
            side="buy",
            entry_price=130.0,
            stop_loss=135.0,
            account_equity=50000.0,
        )


# ── 2. Backtest Robustness (IS/OOS + 2D Grid + Python Export) ────────

def test_robustness_suite_and_python_export():
    # Build deterministic trending + oscillating OHLCV series
    n = 160
    dates = pd.date_range("2025-01-01", periods=n, freq="1D", tz="UTC")
    base = 100.0 + np.linspace(0, 35, n) + 6.0 * np.sin(np.linspace(0, 12, n))
    df = pd.DataFrame(
        {
            "timestamp": dates,
            "open": base - 0.5,
            "high": base + 1.5,
            "low": base - 1.5,
            "close": base,
            "volume": np.full(n, 50000.0),
        }
    )
    dsl = {
        "timeframe": "1d",
        "symbols": ["BTC/USDT"],
        "entry": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 45}],
        },
        "exit": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 65}],
        },
        "filters": [],
        "risk": {"stoploss": -0.05},
    }

    with patch(
        "app.services.universe_backtest_service.UniverseBacktestService.resolve_universe_candles",
        return_value=({"BTC/USDT": df}, "live_market"),
    ):
        res = run_robustness_suite(
            None,  # type: ignore[arg-type]
            dsl=dsl,
            symbols=["BTC/USDT"],
            timeframe="1d",
            stoploss_grid=[3.0, 6.0],
            take_profit_grid=[6.0, 12.0],
        )
    assert res["ok"] is True
    assert "in_sample" in res and "out_of_sample" in res
    assert len(res["param_grid"]["cells"]) == 4
    assert res["verdict"] in ("ROBUST", "CAUTION", "OVERFIT_RISK", "INSUFFICIENT_OOS_TRADES")

    py_code = export_dsl_to_python("Momentum Alpha", dsl)
    assert "class MomentumAlpha:" in py_code
    assert "def generate_signals" in py_code
    assert "compute_all_indicators" in py_code


# ── 3. V3 API Endpoints (Deployments, Sizer, Paper Broker, Journal, Alerts) ──

def test_v3_position_size_and_export_python_endpoints():
    resp = client.post(
        "/api/v2/brokers/position-size",
        json={
            "symbol": "NVDA",
            "side": "buy",
            "entry_price": 140.0,
            "stop_loss": 133.0,
            "take_profit": 161.0,
            "account_equity": 50000.0,
            "risk_pct": 1.0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["recommended_qty"] == 71.0
    assert body["reward_risk_ratio"] == 3.0

    exp = client.post(
        "/api/v2/backtest/export-python",
        json={"name": "Breakout V3", "dsl": {"timeframe": "4h", "symbols": ["ETH/USDT"]}},
    )
    assert exp.status_code == 200
    assert exp.json()["filename"] == "breakout_v3.py"
    assert "class BreakoutV3" in exp.json()["code"]


def test_v3_deployments_alerts_and_journal_lifecycle():
    # 1. Create a managed Paper DSL deployment
    dep_resp = client.post(
        "/api/v2/execution/deployments",
        json={
            "name": "BTC RSI Reversion",
            "symbols": ["BTC/USDT"],
            "timeframe": "1h",
            "broker_provider": "paper",
            "execution_mode": "paper",
            "capital_budget": 10000.0,
            "risk_per_trade_pct": 1.0,
            "dsl": {
                "entry": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 30}]},
                "exit": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 70}]},
            },
        },
    )
    assert dep_resp.status_code == 201
    dep_id = dep_resp.json()["id"]

    # Pause & Resume deployment
    p_resp = client.post(f"/api/v2/execution/deployments/{dep_id}/pause")
    assert p_resp.status_code == 200
    assert p_resp.json()["deployment"]["status"] == "paused"

    r_resp = client.post(f"/api/v2/execution/deployments/{dep_id}/resume")
    assert r_resp.status_code == 200
    assert r_resp.json()["deployment"]["status"] == "active"

    # 2. Place unified Paper Broker order via /api/v2/brokers/orders
    with patch(
        "app.services.market_data_bus.market_data_bus.get_quote",
        new=AsyncMock(return_value={"symbol": "NVDA", "price": 145.0, "change_pct_24h": 1.2, "rsi_14": 54.0}),
    ):
        ord_resp = client.post(
            "/api/v2/brokers/orders",
            json={
                "symbol": "NVDA",
                "side": "buy",
                "qty": 10,
                "order_type": "market",
                "provider_name": "paper",
                "stop_loss": 138.0,
                "take_profit": 160.0,
            },
        )
        assert ord_resp.status_code == 200
        assert ord_resp.json()["provider"] == "paper"
        assert ord_resp.json()["fill_price"] == 145.0

    # 3. Create & evaluate a Price Alert
    al_resp = client.post(
        "/api/v2/alerts-v2",
        json={
            "symbol": "NVDA",
            "condition_type": "price_above",
            "threshold": 140.0,
            "channels": ["inbox"],
            "note": "突破关键阻力位",
        },
    )
    assert al_resp.status_code == 201
    alert_id = al_resp.json()["id"]

    with patch(
        "app.services.market_data_bus.market_data_bus.get_quote",
        new=AsyncMock(return_value={"symbol": "NVDA", "price": 145.0, "change_pct_24h": 1.5, "rsi_14": 58.0}),
    ):
        ev_resp = client.post(f"/api/v2/alerts-v2/{alert_id}/evaluate")
        assert ev_resp.status_code == 200
        assert ev_resp.json()["result"]["triggered"] is True
        assert ev_resp.json()["alert"]["trigger_count"] >= 1

    # 4. Upsert Journal entry & fetch Journal overview
    j_resp = client.post(
        "/api/v2/journal/entries",
        json={
            "trade_ref": "manual:test-nvda-1",
            "account_mode": "live",
            "symbol": "NVDA",
            "side": "long",
            "entry_price": 130.0,
            "exit_price": 145.0,
            "pnl_usd": 1500.0,
            "pnl_pct": 11.54,
            "r_multiple": 2.4,
            "mfe_pct": 13.0,
            "mae_pct": -1.8,
            "setup_tag": "趋势突破",
            "mistake_tags": [],
            "notes": "严格按计划止盈",
        },
    )
    assert j_resp.status_code == 200
    assert j_resp.json()["setup_tag"] == "趋势突破"

    with patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=[])):
        ov_resp = client.get("/api/v2/journal/overview")
    assert ov_resp.status_code == 200
    ov = ov_resp.json()
    assert len(ov["equity_curve"]) >= 1
    assert any(t["trade_ref"] == "manual:test-nvda-1" for t in ov["trades"])

    # Cleanup
    assert client.delete(f"/api/v2/execution/deployments/{dep_id}").status_code == 200
    assert client.delete(f"/api/v2/alerts-v2/{alert_id}").status_code == 200
