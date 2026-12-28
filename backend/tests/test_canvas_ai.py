"""Tests for real-LLM Canvas AI Strategy Copilot (multi-turn + Agent Orchestration)."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

from app.services.llm_service import LLMResponse
from app.services.research.tool_registry import EvidenceLedger


def _empty_evidence(*args, **kwargs):
    return EvidenceLedger(), []


def test_canvas_ai_rejects_nonsense_prompt_with_422(client):
    for bad in ("测试", "test", "你好", "123", "随便"):
        resp = client.post("/api/canvas/ai-generate", json={"prompt": bad, "symbol": "BTC/USDT"})
        assert resp.status_code == 422, f"Expected 422 for '{bad}', got {resp.status_code}: {resp.text}"


def test_canvas_ai_fails_closed_when_no_llm_configured(client):
    with (
        patch("app.routers.canvas_ai.create_llm_service_from_env") as factory,
        patch(
            "app.services.research.strategy_copilot_orchestrator._gather_live_evidence",
            new=AsyncMock(side_effect=_empty_evidence),
        ),
    ):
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
    with (
        patch("app.routers.canvas_ai.create_llm_service_from_env") as factory,
        patch(
            "app.services.research.strategy_copilot_orchestrator._gather_live_evidence",
            new=AsyncMock(side_effect=_empty_evidence),
        ),
    ):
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
    assert "orchestration" in body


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
    with (
        patch("app.routers.canvas_ai.create_llm_service_from_env") as factory,
        patch(
            "app.services.research.strategy_copilot_orchestrator._gather_live_evidence",
            new=AsyncMock(side_effect=_empty_evidence),
        ),
    ):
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
    assert body["orchestration"]["market"] == "us_stock"
    assert "us-hk-equity" in body["orchestration"]["skills_mounted"]


def test_canvas_ai_multiturn_followup_uses_history_and_agent_grounding(client):
    """Regression test: follow-up reply '生成交易策略' after A-share screening prompt must NOT 422."""
    ledger = EvidenceLedger()
    ledger.record(
        tool_name="scan_market_leaderboard",
        agent="quant",
        summary="榜单扫描(a_share/active) 捕获 2 只活跃榜标的：中际旭创(300308.SZ +4.2%)",
        data={
            "leaderboard": [
                {"symbol": "300308.SZ", "name": "中际旭创", "volume_ratio": 5.4, "market_cap_yi": 9.2},
                {"symbol": "002371.SZ", "name": "北方华创", "volume_ratio": 5.1, "market_cap_yi": 8.7},
            ]
        },
        latency_ms=180,
    )
    mock_evidence = AsyncMock(return_value=(ledger, ledger.to_citation_strings()))
    llm_payload = json.dumps({
        "needs_clarification": False,
        "strategy_name": "A股放量小盘动量",
        "rationale": "结合 [E1] 实时活跃榜筛选标的，用成交量突破均量线近似放量条件，日线级别 -6% 止损。",
        "capability_notes": ["市值 < 10 亿作为选股池过滤条件，规则引擎以放量均线突破执行择时。"],
        "dsl": {
            "schema_version": "2.5",
            "timeframe": "1d",
            "symbols": ["300308.SZ", "002371.SZ"],
            "entry": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_cross",
                    "indicator": "volume",
                    "params": {},
                    "cross_indicator": "volume_sma",
                    "cross_params": {"period": 20},
                    "direction": "crosses_above",
                }],
            },
            "exit": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_threshold",
                    "indicator": "rsi",
                    "params": {"period": 14},
                    "operator": ">",
                    "value": 75,
                }],
            },
            "filters": [],
            "position_sizing": {"position_pct": 0.1},
            "risk": {"stoploss": -0.06, "max_open_trades": 3, "trailing_stop": False},
        },
    })

    captured_messages = []

    async def fake_chat(messages, **kwargs):
        captured_messages.extend(messages)
        return LLMResponse(content=llm_payload, model="gpt-6-astra", provider="packyapi", latency_ms=920)

    with (
        patch("app.routers.canvas_ai.create_llm_service_from_env") as factory,
        patch(
            "app.services.research.strategy_copilot_orchestrator._gather_live_evidence",
            new=mock_evidence,
        ),
    ):
        factory.return_value.chat = AsyncMock(side_effect=fake_chat)
        resp = client.post(
            "/api/canvas/ai-generate",
            json={
                "prompt": "生成交易策略",
                "symbol": "AUTO",
                "use_agent_orchestration": True,
                "history": [
                    {"role": "user", "content": "量比大于5，市值小于10亿的 A股"},
                    {"role": "assistant", "content": "请确认交易周期、买卖触发条件以及止损偏好。"},
                ],
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["needs_clarification"] is False
    assert body["valid"] is True
    assert body["orchestration"]["mode"] == "agent_copilot"
    assert body["orchestration"]["market"] == "a_share"
    assert "a-share-t1" in body["orchestration"]["skills_mounted"]
    assert len(body["orchestration"]["evidence"]) == 1
    assert any("T+1" in note for note in body["orchestration"]["risk_review"])
    assert len(body["orchestration"]["capability_notes"]) == 1
    # Verify multi-turn history and A-share T+1 skill reached the LLM
    assert any("量比大于5，市值小于10亿的 A股" in m["content"] for m in captured_messages if m["role"] == "user")
    assert "a-share-t1" in captured_messages[0]["content"]
    mock_evidence.assert_awaited_once()
    assert mock_evidence.call_args.kwargs["target_market"] == "a_share"
    assert mock_evidence.call_args.kwargs["is_screener"] is True


def test_canvas_ai_fast_direct_mode_skips_live_tool_grounding(client):
    llm_payload = json.dumps({
        "needs_clarification": False,
        "strategy_name": "BTC 4h 双均线",
        "rationale": "EMA7 上穿 EMA25 做多，止损 -5%。",
        "dsl": {
            "schema_version": "2.5",
            "timeframe": "4h",
            "symbols": ["BTC/USDT"],
            "entry": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_cross",
                    "indicator": "ema",
                    "params": {"period": 7},
                    "cross_indicator": "ema",
                    "cross_params": {"period": 25},
                    "direction": "crosses_above",
                }],
            },
            "exit": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_cross",
                    "indicator": "ema",
                    "params": {"period": 7},
                    "cross_indicator": "ema",
                    "cross_params": {"period": 25},
                    "direction": "crosses_below",
                }],
            },
            "filters": [],
            "position_sizing": {"position_pct": 0.05},
            "risk": {"stoploss": -0.05, "max_open_trades": 2, "trailing_stop": False},
        },
    })
    mock_evidence = AsyncMock(side_effect=_empty_evidence)
    with (
        patch("app.routers.canvas_ai.create_llm_service_from_env") as factory,
        patch(
            "app.services.research.strategy_copilot_orchestrator._gather_live_evidence",
            new=mock_evidence,
        ),
    ):
        factory.return_value.chat = AsyncMock(
            return_value=LLMResponse(content=llm_payload, model="gpt-6-astra", provider="packyapi", latency_ms=510)
        )
        resp = client.post(
            "/api/canvas/ai-generate",
            json={
                "prompt": "BTC 4小时 EMA7 上穿 EMA25 做多，止损 -5%",
                "symbol": "BTC/USDT",
                "use_agent_orchestration": False,
            },
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["valid"] is True
    assert body["orchestration"]["mode"] == "fast_direct"
    assert body["orchestration"]["evidence"] == []
    mock_evidence.assert_not_awaited()


def test_canvas_ai_self_repairs_invalid_dsl_in_orchestration_mode(client):
    # First pass returns an invalid DSL (missing both entry and exit blocks so validator rejects it),
    # second pass returns a valid DSL.
    broken_payload = json.dumps({
        "needs_clarification": False,
        "strategy_name": "破损草案",
        "rationale": "初始输出缺字段",
        "dsl": {"schema_version": "2.5", "timeframe": "1d", "symbols": ["BTC/USDT"]},
    })
    fixed_payload = json.dumps({
        "needs_clarification": False,
        "strategy_name": "BTC RSI 均值回归",
        "rationale": "已修复缺失的入场与出场规则。",
        "dsl": {
            "schema_version": "2.5",
            "timeframe": "1d",
            "symbols": ["BTC/USDT"],
            "entry": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_threshold",
                    "indicator": "rsi",
                    "params": {"period": 14},
                    "operator": "<",
                    "value": 30,
                }],
            },
            "exit": {
                "logic": "AND",
                "rules": [{
                    "type": "indicator_threshold",
                    "indicator": "rsi",
                    "params": {"period": 14},
                    "operator": ">",
                    "value": 70,
                }],
            },
            "filters": [],
            "position_sizing": {"position_pct": 0.05},
            "risk": {"stoploss": -0.05, "max_open_trades": 3, "trailing_stop": False},
        },
    })
    with (
        patch("app.routers.canvas_ai.create_llm_service_from_env") as factory,
        patch(
            "app.services.research.strategy_copilot_orchestrator._gather_live_evidence",
            new=AsyncMock(side_effect=_empty_evidence),
        ),
    ):
        factory.return_value.chat = AsyncMock(
            side_effect=[
                LLMResponse(content=broken_payload, model="gpt-6-astra", provider="packyapi", latency_ms=400),
                LLMResponse(content=fixed_payload, model="gpt-6-astra", provider="packyapi", latency_ms=350),
            ]
        )
        resp = client.post(
            "/api/canvas/ai-generate",
            json={"prompt": "BTC 日线 RSI 超卖买入超买卖出，止损 -5%", "symbol": "BTC/USDT"},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["valid"] is True
    assert body["orchestration"]["self_repaired"] is True
    assert factory.return_value.chat.await_count == 2
