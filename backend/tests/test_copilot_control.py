"""Tests for AI Copilot Control Plane (Lite/Pro permission-gated App control)."""
from __future__ import annotations

import pytest

from app.models.v3_execution import StrategyDeployment
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.copilot_control_service import clear_pending_actions


@pytest.fixture(autouse=True)
def _clean_copilot_state(session):
    clear_pending_actions()
    AccountRiskFirewall.deactivate_manual_block(db=session, updated_by="test", tenant_id=None)
    yield
    clear_pending_actions()
    AccountRiskFirewall.deactivate_manual_block(db=session, updated_by="test", tenant_id=None)


def test_copilot_state_endpoint(client):
    res = client.get("/api/copilot/state")
    assert res.status_code == 200
    body = res.json()
    assert "deployments_summary" in body
    assert "paper_account" in body
    assert "risk_summary" in body
    assert body["pending_actions"] == []
    assert "engines" in body
    assert set(["antigravity", "claude-code", "qoder", "native"]).issubset(body["engines"].keys())
    assert body["engines"]["native"]["available"] is True
    assert body["mcp_tools_count"] >= 10
    skill_names = {s["name"] for s in body["ops_skills"]}
    assert skill_names == {"alphaloop-strategy-ops", "alphaloop-risk-ops", "alphaloop-live-triage"}


def test_copilot_chat_returns_thinking_and_mcp_tool_chain(client):
    res = client.post(
        "/api/copilot/chat",
        json={
            "message": "帮我看看当前组合收益和风控状态",
            "permission_mode": "balanced",
            "account_mode": "paper",
            "engine": "native",
            "active_route": "/",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["engine_used"] == "native"
    assert "alphaloop-live-triage" in data["skills_used"]
    assert isinstance(data["thinking"]["steps"], list)
    assert len(data["thinking"]["steps"]) >= 2
    assert len(data["tool_chain"]) == 1
    assert data["tool_chain"][0]["tool"] == "alphaloop_get_portfolio_state"
    assert data["tool_chain"][0]["status"] == "done"


def test_mcp_rpc_exposes_control_tools_and_enforces_permission_gate(client, session):
    import json

    # 1) tools/list includes Control Plane tools
    list_res = client.post(
        "/api/mcp/rpc",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert list_res.status_code == 200
    tools = list_res.json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert "alphaloop_get_portfolio_state" in names
    assert "alphaloop_create_strategy_draft" in names
    assert "alphaloop_update_risk_rules" in names
    assert "alphaloop_trigger_emergency_stop" in names

    # 2) L3 risk update via MCP under default balanced mode MUST stage pending approval
    call_l3 = client.post(
        "/api/mcp/rpc",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "alphaloop_update_risk_rules",
                "arguments": {"daily_loss_limit": 2.0, "permission_mode": "balanced"},
            },
        },
    )
    assert call_l3.status_code == 200
    payload = json.loads(call_l3.json()["result"]["content"][0]["text"])
    assert payload["status"] == "pending_confirmation"
    assert payload["tier"] == "L3"
    action_id = payload["pending_action"]["action_id"]

    # Confirming through Copilot endpoint executes the staged MCP mutation
    confirm = client.post(f"/api/copilot/actions/{action_id}/confirm")
    assert confirm.status_code == 200
    assert confirm.json()["status"] == "executed"
    assert confirm.json()["result"]["data"]["daily_loss_limit"] == 2.0

    # 3) L2 strategy draft via MCP under balanced executes directly
    call_l2 = client.post(
        "/api/mcp/rpc",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "alphaloop_create_strategy_draft",
                "arguments": {
                    "symbol": "ETH/USDT",
                    "timeframe": "4h",
                    "stop_loss_pct": 2.2,
                    "auto_deploy_paper": True,
                    "permission_mode": "balanced",
                },
            },
        },
    )
    assert call_l2.status_code == 200
    p2 = json.loads(call_l2.json()["result"]["content"][0]["text"])
    assert p2["status"] == "executed"
    assert session.query(StrategyDeployment).count() == 1


def test_approve_all_stages_l2_strategy_and_confirms(client, session):
    res = client.post(
        "/api/copilot/chat",
        json={
            "message": "帮我生成一个 SOL 1h 趋势突破策略，止损 2%，止盈 6%，并启动模拟盘",
            "permission_mode": "approve_all",
            "account_mode": "paper",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["actions_executed"] == []
    assert len(data["pending_actions"]) == 1
    action = data["pending_actions"][0]
    assert action["action_type"] == "create_strategy_draft"
    assert action["tier"] == "L2"

    # Nothing persisted until confirmed
    assert session.query(StrategyDeployment).count() == 0

    confirm = client.post(f"/api/copilot/actions/{action['action_id']}/confirm")
    assert confirm.status_code == 200
    cdata = confirm.json()
    assert cdata["status"] == "executed"
    assert cdata["result"]["ok"] is True

    deps = session.query(StrategyDeployment).all()
    assert len(deps) == 1
    assert deps[0].symbols == ["SOL/USDT"]
    assert deps[0].stop_loss_pct == 2.0
    assert deps[0].take_profit_pct == 6.0
    assert deps[0].status == "active"


def test_balanced_executes_l2_and_gates_l3(client, session):
    # 1) L2 create + auto-deploy executes immediately in balanced mode
    r1 = client.post(
        "/api/copilot/chat",
        json={
            "message": "新建一个 BTC 4h 均值回归策略，止损 3%，并启动模拟盘",
            "permission_mode": "balanced",
            "account_mode": "paper",
        },
    )
    assert r1.status_code == 200
    assert len(r1.json()["actions_executed"]) == 1
    assert r1.json()["pending_actions"] == []

    # 2) L2 tune deployment params executes immediately
    r2 = client.post(
        "/api/copilot/chat",
        json={
            "message": "把 BTC 策略的止损调整到 1.8%，止盈调整到 5.5%",
            "permission_mode": "balanced",
            "account_mode": "paper",
        },
    )
    assert r2.status_code == 200
    assert len(r2.json()["actions_executed"]) == 1
    dep = session.query(StrategyDeployment).first()
    assert dep is not None
    assert dep.stop_loss_pct == 1.8
    assert dep.take_profit_pct == 5.5

    # 3) L2 pause paper deployment executes immediately
    r3 = client.post(
        "/api/copilot/chat",
        json={"message": "暂停 BTC 策略", "permission_mode": "balanced"},
    )
    assert r3.status_code == 200
    session.refresh(dep)
    assert dep.status == "paused"

    # 4) L3 global risk rule update MUST require confirmation in balanced mode
    r4 = client.post(
        "/api/copilot/chat",
        json={"message": "把单日最大亏损设成 3%，最大回撤设成 12%", "permission_mode": "balanced"},
    )
    assert r4.status_code == 200
    assert r4.json()["actions_executed"] == []
    assert len(r4.json()["pending_actions"]) == 1
    aid = r4.json()["pending_actions"][0]["action_id"]

    # Rejecting cleans it up cleanly
    rej = client.post(f"/api/copilot/actions/{aid}/reject")
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"
    assert client.post(f"/api/copilot/actions/{aid}/confirm").status_code == 404


def test_full_auto_executes_l3_risk_and_emergency_stop(client, session):
    dep = StrategyDeployment(
        tenant_id=None,
        name="SOL Momentum Paper",
        symbols=["SOL/USDT"],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=10000.0,
    )
    session.add(dep)
    session.commit()

    # Update risk rules immediately under full_auto
    r1 = client.post(
        "/api/copilot/chat",
        json={"message": "把单日最大亏损改为 2.5%，连亏 4 笔熔断", "permission_mode": "full_auto"},
    )
    assert r1.status_code == 200
    assert len(r1.json()["actions_executed"]) == 1
    assert r1.json()["pending_actions"] == []
    res_data = r1.json()["actions_executed"][0]["result"]["data"]
    assert res_data["daily_loss_limit"] == 2.5
    assert res_data["consecutive_losses_limit"] == 4

    # Emergency stop pauses active deployment & activates firewall lock
    r2 = client.post(
        "/api/copilot/chat",
        json={"message": "立即触发紧急停止", "permission_mode": "full_auto"},
    )
    assert r2.status_code == 200
    assert len(r2.json()["actions_executed"]) == 1
    session.refresh(dep)
    assert dep.status == "paused"
    assert len(AccountRiskFirewall.current_locks(tenant_id=None)) > 0

    # Unblock new entries
    r3 = client.post(
        "/api/copilot/chat",
        json={"message": "解除禁开仓", "permission_mode": "full_auto"},
    )
    assert r3.status_code == 200
    assert len(AccountRiskFirewall.current_locks(tenant_id=None)) == 0


def test_copilot_refuses_a_threshold_the_firewall_cannot_enforce(session):
    """A threshold of 0 or less is substituted by the DSL default at enforcement time,
    so the copilot must refuse it instead of storing a limit that is never in force."""
    import asyncio

    from app.services.copilot_control_service import CopilotControlService

    svc = CopilotControlService()
    for params in ({"daily_loss_limit": 0}, {"weekly_loss_limit": -2}, {"consecutive_losses_limit": 0}):
        res = asyncio.run(
            svc._execute_action("update_risk_rules", params, session, None, None, "approve_all")
        )
        assert res["ok"] is False, params


def test_copilot_refuses_a_percentage_that_would_read_back_as_a_fraction(session):
    """A percentage is stored as a fraction, so a limit above 100 would be reported and
    enforced 100x smaller than the number the operator approved."""
    import asyncio

    from app.services.copilot_control_service import CopilotControlService

    svc = CopilotControlService()
    for params in ({"daily_loss_limit": 150}, {"weekly_loss_limit": 100.5}, {"max_drawdown": 101}):
        res = asyncio.run(
            svc._execute_action("update_risk_rules", params, session, None, None, "approve_all")
        )
        assert res["ok"] is False, params
