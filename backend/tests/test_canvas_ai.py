"""Tests for real-LLM Canvas AI Strategy Generator (zero fake fallback, strict intent validation)."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

from app.services.llm_service import LLMResponse


def test_canvas_ai_rejects_nonsense_prompt_with_422(client):
    for bad in ("测试", "test", "你好", "123", "随便"):
        resp = client.post("/api/canvas/ai-generate", json={"prompt": bad, "symbol": "BTC/USDT"})
        assert resp.status_code == 422, f"Expected 422 for '{bad}', got {resp.status_code}: {resp.text}"


def test_canvas_ai_fails_closed_when_no_llm_configured(client):
    with patch("app.routers.canvas_ai.create_llm_service_from_env") as factory:
        factory.return_value.chat = AsyncMock(
            side_effect=RuntimeError("No LLM provider configured. Add one via Settings > LLM Providers.")
        )
        resp = client.post(
            "/api/canvas/ai-generate",
            json={"prompt": "BTC 4小时 EMA7 上穿 EMA25 做多，止损 -5%", "symbol": "BTC/USDT"},
        )
    assert resp.status_code == 503
    assert "尚未配置" in resp.json()["detail"]


def test_canvas_ai_supports_llm_clarification_without_fake_dsl(client):
    clarify_json = json.dumps({
        "needs_clarification": True,
        "question": "请补充你想交易的市场（如 Crypto / 美股 / A股）以及入场条件。",
    })
    with patch("app.routers.canvas_ai.create_llm_service_from_env") as factory:
        factory.return_value.chat = AsyncMock(
            return_value=LLMResponse(content=clarify_json, model="gpt-6-astra", provider="packyapi", latency_ms=420)
        )
        resp = client.post(
            "/api/canvas/ai-generate",
            json={"prompt": "帮我随便写一个能赚钱的高胜率策略吧", "symbol": "AUTO"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["needs_clarification"] is True
    assert body["dsl"] is None
    assert body["provider"] == "packyapi"
    assert body["model"] == "gpt-6-astra"


def test_canvas_ai_calls_tenant_llm_and_returns_validated_dsl(client):
    real_llm_payload = json.dumps({
        "needs_clarification": False,
        "strategy_name": "NVDA 日线均线突破",
        "rationale": "收盘价上穿 20 日均线确认趋势启动，跌破均线或触发 -6% 止损离场。",
        "dsl": {
            "schema_version": "2.5",
            "timeframe": "1d",
            "symbols": ["NVDA"],
            "entry": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_cross",
                    "indicator": "close",
                    "params": {},
                    "cross_indicator": "ema",
                    "cross_params": {"period": 20},
                    "direction": "crosses_above",
                }],
            },
            "exit": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_cross",
                    "indicator": "close",
                    "params": {},
                    "cross_indicator": "ema",
                    "cross_params": {"period": 20},
                    "direction": "crosses_below",
                }],
            },
            "filters": [],
            "position_sizing": {"position_pct": 0.1},
            "risk": {"stoploss": -0.06, "max_open_trades": 3, "trailing_stop": False},
        },
    })
    with patch("app.routers.canvas_ai.create_llm_service_from_env") as factory:
        factory.return_value.chat = AsyncMock(
            return_value=LLMResponse(content=real_llm_payload, model="claude-sonnet-5", provider="packyapi", latency_ms=1150)
        )
        resp = client.post(
            "/api/canvas/ai-generate",
            json={"prompt": "美股 NVDA 日线收盘价上穿 20 日均线买入，跌破离场，止损 -6%", "symbol": "NVDA"},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["needs_clarification"] is False
    assert body["valid"] is True
    assert body["provider"] == "packyapi"
    assert body["model"] == "claude-sonnet-5"
    assert body["suggested_name"] == "NVDA 日线均线突破"
    assert body["dsl"]["symbols"] == ["NVDA"]
    assert body["dsl"]["risk"]["stoploss"] == -0.06
