"""Tests for exchange-native Bracket SL/TP orders & NautilusTrader Sidecar execution driver."""
from __future__ import annotations

import ast
import json
import time
from unittest.mock import AsyncMock, patch

import pytest

from app.config import settings
from app.services.execution_drivers import (
    compile_dsl_to_nautilus_strategy,
    sign_sidecar_payload,
    verify_sidecar_signature,
)
from app.services.providers.categories.cex.alpaca import AlpacaProvider
from app.services.providers.categories.cex.okx import OKXProvider


# ── 1. Exchange-Native Bracket Orders (OKX v5 attachAlgoOrds & Alpaca) ──

@pytest.mark.asyncio
async def test_okx_place_order_attaches_native_sl_tp_algo_ords():
    okx = OKXProvider()
    captured: dict = {}

    async def fake_request(method, path, credentials, config, *, params=None, payload=None, signed=True):
        if path == "/api/v5/trade/order":
            captured["payload"] = payload
            return {"code": "0", "data": [{"ordId": "okx-bracket-1", "sCode": "0", "sMsg": ""}]}
        return {"code": "0", "data": []}

    with (
        patch.object(okx, "get_account_config", new=AsyncMock(return_value={"has_trade_perm": True, "pos_mode": "net_mode"})),
        patch.object(okx, "get_instrument", new=AsyncMock(return_value={"lotSz": "0.001", "tickSz": "0.1", "minSz": "0.001"})),
        patch.object(okx, "_request", side_effect=fake_request),
    ):
        res = await okx.place_order(
            {"api_key": "k", "api_secret": "s", "passphrase": "p"},
            {"mode": "demo"},
            symbol="BTC/USDT",
            side="buy",
            qty=0.05,
            order_type="limit",
            limit_price=60000.0,
            stop_loss=58000.05,
            take_profit=66000.05,
        )

    assert res["bracket_attached"] is True
    assert res["bracket_mode"] == "exchange_native"
    assert res["stop_loss"] == 58000.0
    assert res["take_profit"] == 66000.0
    algo = captured["payload"]["attachAlgoOrds"][0]
    assert algo["slTriggerPx"] == "58000"
    assert algo["slOrdPx"] == "-1"
    assert algo["tpTriggerPx"] == "66000"
    assert algo["tpOrdPx"] == "-1"


@pytest.mark.asyncio
async def test_okx_rejects_inverted_stop_loss_polarity():
    okx = OKXProvider()
    with (
        patch.object(okx, "get_account_config", new=AsyncMock(return_value={"has_trade_perm": True, "pos_mode": "net_mode"})),
        patch.object(okx, "get_instrument", new=AsyncMock(return_value={"lotSz": "0.001", "tickSz": "0.1", "minSz": "0.001"})),
    ):
        with pytest.raises(ValueError, match="止损价"):
            await okx.place_order(
                {"api_key": "k", "api_secret": "s", "passphrase": "p"},
                {"mode": "demo"},
                symbol="BTC/USDT",
                side="buy",
                qty=0.05,
                order_type="limit",
                limit_price=60000.0,
                stop_loss=62000.0,  # invalid for buy
                take_profit=66000.0,
            )


@pytest.mark.asyncio
async def test_alpaca_place_order_bracket_and_oto():
    alpaca = AlpacaProvider()
    sent_payloads: list[dict] = []

    async def fake_json(method, path, credentials, config, *, payload=None):
        sent_payloads.append(dict(payload or {}))
        return {
            "id": f"alp-{len(sent_payloads)}",
            "symbol": payload["symbol"],
            "side": payload["side"],
            "type": payload["type"],
            "order_class": payload.get("order_class", "simple"),
            "qty": payload["qty"],
            "status": "accepted",
        }

    with patch.object(alpaca, "_request_json", side_effect=fake_json):
        res_bracket = await alpaca.place_order(
            {"api_key": "k", "api_secret": "s"},
            {"mode": "paper"},
            symbol="NVDA",
            side="buy",
            qty=10,
            order_type="limit",
            limit_price=140.0,
            time_in_force="ioc",  # must upgrade to gtc for bracket
            stop_loss=133.0,
            take_profit=161.0,
        )
        res_oto = await alpaca.place_order(
            {"api_key": "k", "api_secret": "s"},
            {"mode": "paper"},
            symbol="AAPL",
            side="buy",
            qty=5,
            order_type="market",
            stop_loss=210.0,
        )

    assert res_bracket["order_class"] == "bracket"
    assert res_bracket["bracket_attached"] is True
    assert res_bracket["bracket_mode"] == "exchange_native"
    assert sent_payloads[0]["order_class"] == "bracket"
    assert sent_payloads[0]["time_in_force"] == "gtc"
    assert sent_payloads[0]["stop_loss"] == {"stop_price": "133.0"}
    assert sent_payloads[0]["take_profit"] == {"limit_price": "161.0"}

    assert res_oto["order_class"] == "oto"
    assert sent_payloads[1]["order_class"] == "oto"
    assert "take_profit" not in sent_payloads[1]


# ── 2. NautilusTrader Compiler, HMAC Security & Sidecar API Flow ─────

def test_nautilus_dsl_compiler_outputs_valid_python_strategy():
    dsl = {
        "timeframe": "1h",
        "symbols": ["BTC/USDT"],
        "entry": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 32}]},
        "exit": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 72}]},
    }
    compiled = compile_dsl_to_nautilus_strategy(
        "BTC Momentum Alpha",
        dsl,
        deployment_id=42,
        symbols=["BTC/USDT"],
        timeframe="1h",
        broker_provider="okx",
        capital_budget=25000.0,
        risk_per_trade_pct=1.0,
        stop_loss_pct=2.5,
        take_profit_pct=7.5,
    )
    assert compiled["venue"] == "OKX"
    assert compiled["primary_instrument"] == "BTC-USDT.OKX"
    assert compiled["class_name"] == "BtcMomentumAlphaNautilusStrategy"
    # Verify generated Python parses cleanly with ast.parse
    tree = ast.parse(compiled["code"])
    class_names = {node.name for node in tree.body if isinstance(node, ast.ClassDef)}
    assert "BtcMomentumAlphaNautilusStrategy" in class_names
    assert "BtcMomentumAlphaNautilusStrategyConfig" in class_names
    assert "self.order_factory.bracket(" in compiled["code"]


def test_sidecar_hmac_verification_enforces_signature_and_replay_window():
    secret = "super-secret-hmac-key-32bytes"
    body = b'{"deployment_id":1,"qty":0.1}'
    ts = str(int(time.time()))
    sig = sign_sidecar_payload(secret, ts, body)

    assert verify_sidecar_signature(secret, ts, sig, body) is True
    assert verify_sidecar_signature(secret, ts, "bad" + sig[3:], body) is False
    assert verify_sidecar_signature("", ts, sig, body) is False
    # Expired timestamp (> 300s old) must be rejected
    old_ts = str(int(time.time()) - 600)
    old_sig = sign_sidecar_payload(secret, old_ts, body)
    assert verify_sidecar_signature(secret, old_ts, old_sig, body) is False


def test_nautilus_deployment_driver_endpoints_and_signed_fill_webhook(client, monkeypatch):
    monkeypatch.setattr(settings, "nautilus_sidecar_url", "")
    monkeypatch.setattr(settings, "nautilus_sidecar_secret", "test-sidecar-secret-12345")

    # 1. Driver status endpoint reports both native_oms and nautilus_sidecar
    drv = client.get("/api/v2/execution/drivers")
    assert drv.status_code == 200
    names = {d["driver"] for d in drv.json()["drivers"]}
    assert names == {"native_oms", "nautilus_sidecar"}

    # 2. Deploying to nautilus_sidecar without sidecar URL fails closed (paused + clear error, never silently runs native)
    dep_resp = client.post(
        "/api/v2/execution/deployments",
        json={
            "name": "OKX Nautilus Live",
            "symbols": ["BTC/USDT"],
            "timeframe": "1h",
            "broker_provider": "okx",
            "execution_mode": "broker_demo",
            "engine_driver": "nautilus_sidecar",
            "capital_budget": 15000.0,
            "dsl": {"entry": {"logic": "AND", "rules": []}, "exit": {"logic": "AND", "rules": []}},
        },
    )
    assert dep_resp.status_code == 201
    dep = dep_resp.json()
    assert dep["engine_driver"] == "nautilus_sidecar"
    assert dep["status"] == "paused"
    assert "NautilusTrader Sidecar" in (dep["last_error"] or "")
    dep_id = dep["id"]

    # 3. Download compiled Nautilus strategy bundle
    b_resp = client.get(f"/api/v2/execution/deployments/{dep_id}/nautilus-bundle")
    assert b_resp.status_code == 200
    bundle = b_resp.json()
    assert bundle["instrument_id"] == "BTC-USDT.OKX"
    assert "docker-compose.nautilus.yml" in bundle["launch_command"]
    ast.parse(bundle["strategy_code"])

    # 4. Signed fill webhook rejects unsigned requests and records signed fills into Journal & Deployment
    fill_payload = {
        "deployment_id": dep_id,
        "order_id": "naut-ord-991",
        "symbol": "BTC/USDT",
        "side": "buy",
        "qty": 0.15,
        "price": 62500.0,
        "realized_pnl": 320.5,
    }
    raw = json.dumps(fill_payload, separators=(",", ":")).encode("utf-8")

    # Unsigned -> 401
    bad = client.post("/api/v2/execution/sidecar/fills", content=raw, headers={"Content-Type": "application/json"})
    assert bad.status_code == 401

    # Properly HMAC-signed -> 200 & persisted
    ts = str(int(time.time()))
    sig = sign_sidecar_payload("test-sidecar-secret-12345", ts, raw)
    ok = client.post(
        "/api/v2/execution/sidecar/fills",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-AlphaLoop-Timestamp": ts,
            "X-AlphaLoop-Signature": sig,
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["recorded"] is True
    assert body["total_orders"] == 1
    assert body["realized_pnl"] == 320.5

    # Cleanup
    assert client.delete(f"/api/v2/execution/deployments/{dep_id}").status_code == 200


def test_system_services_excludes_legacy_freqtrade_and_unconfigured_env_spam(client):
    resp = client.get("/api/system/services")
    assert resp.status_code == 200
    body = resp.json()
    svcs = body["services"]
    # Legacy unused items must no longer pollute the service monitor
    for legacy in ("freqtrade", "ollama", "openai", "anthropic", "deepseek", "telegram"):
        assert legacy not in svcs
    # Real V3 core & optional items are present
    assert svcs["backend"]["status"] == "connected"
    assert svcs["execution_engine"]["status"] == "connected"
    assert svcs["broker_channels"]["status"] == "connected"
    assert svcs["nautilus_sidecar"]["tier"] == "optional"

