"""Tests for TradingAgents v3 Configurable Agent Execution Framework."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.domain.command import CommandBusCommand
from app.models.agent_signal import AgentProfile
from app.services.llm_service import LLMResponse
from app.services.research.spec_loader import load_effective_agent_specs
from app.workers.agent_task_handler import RunAgentTaskHandler


def _fake_cio_json() -> str:
    return (
        '{"rating":"Buy","direction":"long","confidence":0.81,"uncertainty":0.19,"risk_level":"medium",'
        '"summary":"量化动量与反操纵雷达共振看多 [E1]。",'
        '"facts":["BTC/USDT 收盘走强 [E1]"],'
        '"agent_opinions":{"quant":{"stance":"bullish","confidence":0.82,"reasoning":"均线多头排列 [E1]"}},'
        '"model_interpretation":"趋势延续。",'
        '"trading_implication":"逢回调低吸，严格止损。",'
        '"risk_warning":"警惕短期插针。",'
        '"strategy_impact":"可纳入多头跟踪。",'
        '"evidence":["[E1] get_price_and_technicals"]}'
    )


def test_catalog_sync_presets_and_toggle(client):
    cat = client.get("/api/agents/catalog")
    assert cat.status_code == 200
    body = cat.json()
    assert body["engine"] == "tradingagents_v5_dual_track"
    assert len(body["tools"]) >= 15
    assert len(body["skills"]) >= 7
    assert len(body["presets"]) == 9

    sync = client.post("/api/agents/sync-presets", json={})
    assert sync.status_code == 200
    assert len(sync.json()["created"]) == 9

    agents = client.get("/api/agents").json()["agents"]
    quant = next(a for a in agents if a["name"] == "quant")
    assert quant["is_builtin"] is True
    assert quant["stage"] == "specialist"
    assert quant["status"] == "active"

    # Toggle quant to paused
    tog = client.patch(f"/api/agents/{quant['id']}/toggle")
    assert tog.status_code == 200
    assert tog.json()["status"] == "paused"

    # Reset quant back to active .md default
    rst = client.post("/api/agents/sync-presets", json={"reset_name": "quant"})
    assert rst.status_code == 200
    assert "quant" in rst.json()["reset"]
    assert client.get(f"/api/agents/{quant['id']}").json()["status"] == "active"


def test_load_effective_agent_specs_applies_db_overrides_and_custom_specialists(session):
    session.add(
        AgentProfile(
            name="quant",
            kind="specialist",
            status="paused",
            runtime_type="native",
            allowed_tools=["get_price_and_technicals"],
            max_turns=6,
            system_prompt="Custom quant instructions",
        )
    )
    session.add(
        AgentProfile(
            name="hotmoney_hunter",
            kind="specialist",
            status="active",
            runtime_type="native",
            model="reasoning",
            allowed_tools=["get_realtime_news", "search_rag_knowledge"],
            max_turns=3,
            system_prompt="专注游资连板与题材催化分析。",
        )
    )
    session.commit()

    effective = load_effective_agent_specs(session)
    assert effective["quant"].enabled is False
    assert effective["quant"].instructions == "Custom quant instructions"
    assert effective["quant"].steps == 6
    assert "hotmoney_hunter" in effective
    assert effective["hotmoney_hunter"].is_builtin is False
    assert effective["hotmoney_hunter"].stage == "specialist"
    assert effective["hotmoney_hunter"].tools == ["get_realtime_news", "search_rag_knowledge"]


def test_run_agent_task_handler_executes_tradingagents_v3_and_saves_rag(session, monkeypatch):
    async def fake_klines(symbol, timeframe):
        return [
            [1700000000000, "100", "105", "98", "103", "1000"],
            [1700086400000, "103", "110", "101", "109", "1500"],
        ]

    monkeypatch.setattr("app.services.research.report_builder.fetch_public_klines", fake_klines)

    profile = AgentProfile(
        name="btc_hunter",
        kind="hunter",
        status="active",
        runtime_type="native",
        cwd="BTC/USDT,ETH/USDT",
        output_target="growth",
        trigger_type="schedule",
        allowed_tools=["get_price_and_technicals"],
        max_turns=2,
        system_prompt="巡检 BTC/USDT 突破结构。",
    )
    session.add(profile)
    session.flush()

    cmd = CommandBusCommand(
        command_type="run_agent_task",
        aggregate_type="agent_profile",
        payload={
            "agent_id": profile.id,
            "agent_name": profile.name,
            "symbol": "BTC/USDT",
            "asset_type": "crypto",
            "output_target": "growth",
            "runtime_type": "native",
        },
        status="running",
        idempotency_key="test-agent-v3-run-1",
        requested_by="test",
    )
    session.add(cmd)
    session.commit()

    fake_resp = LLMResponse(
        content=_fake_cio_json(),
        model="mock-v3",
        provider="mock",
        tokens_used=120,
        latency_ms=42,
    )
    with patch("app.workers.agent_task_handler.LLMService") as mock_llm_cls:
        llm = AsyncMock()
        llm.chat = AsyncMock(return_value=fake_resp)
        mock_llm_cls.return_value = llm

        handler = RunAgentTaskHandler()
        result = handler.execute(cmd, session)
        session.commit()

    assert result["symbol"] == "BTC/USDT"
    assert result["rating"] == "Buy"
    assert result["research_run_id"] is not None
    assert result["saved_rag_doc_id"] is not None
    assert cmd.payload["result"]["research_run_id"] == result["research_run_id"]
