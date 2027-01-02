"""Comprehensive unit & integration tests for AlphaLoop V3 unified platform engines."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd
import pytest

from app.services.backtest_robustness_service import export_dsl_to_python, run_robustness_suite
from app.services.position_sizer import compute_position_size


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
    assert res["verdict"] in (
        "ROBUST",
        "CAUTION",
        "OVERFIT_RISK",
        "INSUFFICIENT_OOS_TRADES",
        "INSUFFICIENT_IS_EDGE",
        "DATA_UNAVAILABLE",
    )
    for slice_metrics in (res["in_sample"], res["out_of_sample"]):
        assert slice_metrics["available"] is True
        if slice_metrics["total_trades"] == 0:
            assert slice_metrics["sharpe_ratio"] is None
            assert slice_metrics["win_rate"] is None
    assert res["plateau_cells_total"] == 4
    assert 0 <= res["plateau_cells_evaluated"] <= 4

    py_code = export_dsl_to_python("Momentum Alpha", dsl)
    assert "class MomentumAlpha:" in py_code
    assert "def generate_signals" in py_code
    assert "compute_all_indicators" in py_code


# ── 3. V3 API Endpoints (Deployments, Sizer, Paper Broker, Journal, Alerts) ──

def test_v3_position_size_and_export_python_endpoints(client):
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


def test_v3_deployments_alerts_and_journal_lifecycle(client):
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
        assert ord_resp.json()["fill_price"] == pytest.approx(145.0 * 1.0005, rel=1e-5)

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


def _deployment_stub(dsl_snapshot):
    from types import SimpleNamespace

    return SimpleNamespace(
        id=1,
        name="stub",
        strategy_id=None,
        strategy_version_id=None,
        symbols=[],
        dsl_snapshot=dsl_snapshot,
        timeframe="4h",
        broker_provider="paper",
        execution_mode="paper",
        engine_driver="native_oms",
        sidecar_metadata={},
        status="active",
        capital_budget=10000.0,
        risk_per_trade_pct=1.0,
        max_open_positions=3,
        stop_loss_pct=5.0,
        take_profit_pct=None,
        last_evaluated_at=None,
        last_signal=None,
        last_error=None,
        total_orders=0,
        realized_pnl=0.0,
        created_at=None,
    )


@pytest.mark.parametrize("bad_top_k", ["abc", {}, [], True, None, float("nan"), float("inf")])
def test_serialize_deployment_handles_invalid_top_k(bad_top_k):
    from app.routers.v3_platform import _serialize_deployment

    out = _serialize_deployment(_deployment_stub({"universe": {"mode": "dynamic_screener", "top_k": bad_top_k}}))
    assert out["universe_top_k"] is None
    assert out["universe_mode"] == "dynamic_screener"
    assert out["engine_profile"] is None


def test_serialize_deployment_universe_defaults_and_profile():
    from app.routers.v3_platform import _serialize_deployment

    explicit = _serialize_deployment(_deployment_stub(None))
    assert explicit["universe_mode"] == "explicit"
    assert explicit["universe_top_k"] is None
    assert explicit["engine_profile"] is None

    apex = _serialize_deployment(
        _deployment_stub(
            {
                "universe": {"mode": "dynamic_screener", "top_k": 512.0},
                "engine_profile": "  apex_512_monster_4h  ",
            }
        )
    )
    assert apex["universe_mode"] == "dynamic_screener"
    assert apex["universe_top_k"] == 512
    assert isinstance(apex["universe_top_k"], int)
    assert apex["engine_profile"] == "apex_512_monster_4h"


@pytest.mark.parametrize("mode", ["live", "broker_demo"])
def test_serialize_deployment_marks_broker_pnl_as_realized_only(mode):
    """Only the paper ledger is aggregated, so a broker/live deployment's unrealized 0.0 and the
    "total" built from it are placeholders rather than measurements."""
    from app.routers.v3_platform import _serialize_deployment

    paper = _serialize_deployment(
        _deployment_stub(None),
        {
            "realized_pnl": 12.5,
            "unrealized_pnl": -3.0,
            "total_pnl": 9.5,
            "open_positions_count": 2,
            "closed_trades_count": 4,
            "win_rate": 50.0,
        },
    )
    assert paper["unrealized_pnl_known"] is True
    assert paper["total_pnl_known"] is True
    assert paper["total_pnl"] == 9.5

    broker = _deployment_stub(None)
    broker.execution_mode = mode
    broker.realized_pnl = 40.0
    out = _serialize_deployment(broker, None)
    assert out["unrealized_pnl_known"] is False
    assert out["total_pnl_known"] is False
    assert out["realized_pnl"] == 40.0
    assert out["unrealized_pnl"] == 0.0
    assert out["total_pnl"] == 40.0


def test_deployments_api_exposes_universe_and_engine_metadata(client):
    created = client.post(
        "/api/v2/execution/deployments",
        json={
            "name": "APEX Dynamic Pool",
            "symbols": [],
            "timeframe": "4h",
            "dsl": {
                "universe": {"mode": "dynamic_screener", "top_k": 512},
                "engine_profile": "apex_512_monster_4h",
            },
        },
    )
    assert created.status_code == 201
    body = created.json()
    dep_id = body["id"]
    assert body["universe_mode"] == "dynamic_screener"
    assert body["universe_top_k"] == 512
    assert body["engine_profile"] == "apex_512_monster_4h"

    listed = client.get("/api/v2/execution/deployments")
    assert listed.status_code == 200
    match = next((d for d in listed.json()["deployments"] if d["id"] == dep_id), None)
    assert match is not None
    assert match["universe_mode"] == "dynamic_screener"
    assert match["universe_top_k"] == 512
    assert match["engine_profile"] == "apex_512_monster_4h"

    assert client.delete(f"/api/v2/execution/deployments/{dep_id}").status_code == 200


# ── 4. Security & Multi-Tenant SaaS Isolation Hardening ──────────────

def test_secret_redactor_scrubs_exchange_webhook_and_search_tokens():
    from app.security.secret_redactor import redact_secrets

    sample = (
        "OK-ACCESS-KEY: abcdef123456 OK-ACCESS-PASSPHRASE=my_secret_pass "
        "https://oapi.dingtalk.com/robot/send?access_token=dingtalktoken1234567890&sign=abc123456789 "
        "SEC0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef "
        "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=wecomsecretkey987654 "
        "AT_wxpushertoken1234567890 tvly-tavilysecretkey1234567890 "
        "bot123456789:AAH_telegram_secret_token_999999 "
        "Authorization: Bearer futu_oauth_token_super_secret_123456"
    )
    scrubbed = redact_secrets(sample)
    for leaked in (
        "abcdef123456",
        "my_secret_pass",
        "dingtalktoken1234567890",
        "abc123456789",
        "SEC0123456789",
        "wecomsecretkey987654",
        "AT_wxpushertoken1234567890",
        "tvly-tavilysecretkey1234567890",
        "AAH_telegram_secret_token_999999",
        "futu_oauth_token_super_secret_123456",
    ):
        assert leaked not in scrubbed, f"Secret leaked after redaction: {leaked}"


def test_v3_strict_tenant_isolation_blocks_cross_tenant_and_null_bleed(session):
    from app.domain.paper_signal import PaperSignalPosition
    from app.domain.signal import SignalIdentity
    from app.models.tenant import Tenant
    from app.models.v3_execution import PriceAlertRule, StrategyDeployment, TradeJournalEntry
    from app.services.portfolio_journal_service import PortfolioJournalService
    from app.services.providers.categories.cex.paper import PaperBrokerService

    t1 = Tenant(slug="iso-t1", name="Tenant One")
    t2 = Tenant(slug="iso-t2", name="Tenant Two")
    s1, s2, s3 = SignalIdentity(), SignalIdentity(), SignalIdentity()
    session.add_all([t1, t2, s1, s2, s3])
    session.flush()

    # Seed Tenant 1, Tenant 2, and a legacy NULL-tenant row
    session.add_all([
        StrategyDeployment(tenant_id=t1.id, name="T1 Strat", symbols=["BTC/USDT"], timeframe="1h", broker_provider="paper", execution_mode="paper", status="active"),
        StrategyDeployment(tenant_id=t2.id, name="T2 Strat", symbols=["ETH/USDT"], timeframe="1h", broker_provider="paper", execution_mode="paper", status="active"),
        StrategyDeployment(tenant_id=None, name="Legacy Null Strat", symbols=["SOL/USDT"], timeframe="1h", broker_provider="paper", execution_mode="paper", status="active"),
        PriceAlertRule(tenant_id=t1.id, symbol="NVDA", condition_type="price_above", threshold=100.0, enabled=True),
        PriceAlertRule(tenant_id=t2.id, symbol="AAPL", condition_type="price_above", threshold=200.0, enabled=True),
        TradeJournalEntry(tenant_id=t1.id, trade_ref="t1-trade", account_mode="live", symbol="NVDA", side="long", pnl_usd=100.0),
        TradeJournalEntry(tenant_id=t2.id, trade_ref="t2-trade", account_mode="live", symbol="AAPL", side="long", pnl_usd=200.0),
        TradeJournalEntry(tenant_id=None, trade_ref="null-trade", account_mode="live", symbol="TSLA", side="long", pnl_usd=300.0),
        PaperSignalPosition(tenant_id=t1.id, signal_id=s1.id, symbol="NVDA", source_type="paper", side="long", entry_price=100.0, current_price=110.0, size_usdt=1000.0, status="open", pnl_pct=10.0, pnl_usdt=100.0),
        PaperSignalPosition(tenant_id=t2.id, signal_id=s2.id, symbol="AAPL", source_type="paper", side="long", entry_price=200.0, current_price=210.0, size_usdt=1000.0, status="open", pnl_pct=5.0, pnl_usdt=50.0),
        PaperSignalPosition(tenant_id=None, signal_id=s3.id, symbol="TSLA", source_type="paper", side="long", entry_price=300.0, current_price=310.0, size_usdt=1000.0, status="open", pnl_pct=3.3, pnl_usdt=33.0),
    ])
    session.commit()

    # PaperBrokerService must only see Tenant 1 positions (never Tenant 2 or NULL)
    import asyncio
    t1_acct = asyncio.run(PaperBrokerService().get_account_summary(session, tenant_id=t1.id))
    assert t1_acct["open_count"] == 1
    assert t1_acct["unrealized_pnl"] == 100.0

    # Journal overview must only see Tenant 1 entries (never Tenant 2 or NULL)
    with patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=[])):
        ov = asyncio.run(PortfolioJournalService().get_overview(session, tenant_id=t1.id))
    refs = {t["trade_ref"] for t in ov["trades"]}
    assert "t1-trade" in refs
    assert "t2-trade" not in refs
    assert "null-trade" not in refs


def test_mismatched_broker_provider_and_execution_mode_is_rejected(client):
    """Order routing treats `broker_provider == "paper" or execution_mode == "paper"` as paper,
    while the risk gate only runs when `execution_mode != "paper"`.

    Before: `paper` + `live` created a deployment that is refused forever (nothing publishes
    paper equity to the firewall), and `okx` + `paper` created one that trades on the paper
    broker while claiming a real one.
    """
    base = {
        "name": "Mismatch",
        "symbols": ["BTC/USDT"],
        "timeframe": "1h",
        "dsl": {
            "entry": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 30}]},
            "exit": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 70}]},
        },
    }

    paper_live = client.post(
        "/api/v2/execution/deployments",
        json={**base, "broker_provider": "paper", "execution_mode": "live"},
    )
    assert paper_live.status_code == 422

    okx_paper = client.post(
        "/api/v2/execution/deployments",
        json={**base, "broker_provider": "okx", "execution_mode": "paper"},
    )
    assert okx_paper.status_code == 422

    # The consistent combinations stay creatable.
    ok = client.post(
        "/api/v2/execution/deployments",
        json={**base, "broker_provider": "paper", "execution_mode": "paper"},
    )
    assert ok.status_code == 201
