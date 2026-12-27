"""Tests for V5.1 configurable Skills, External MCP Client, Dual-Track presets, and industry resolution."""
from __future__ import annotations

import pytest

from app.services.mcp_client import _parse_mcp_response_body, validate_external_mcp_url
from app.services.research.multi_agent_orchestrator import _resolve_research_track
from app.services.research.spec_loader import (
    ACTIVE_V5_BUILTIN_NAMES,
    load_effective_skill_specs,
    select_skills_for_market,
)


def test_dual_track_resolution():
    assert _resolve_research_track(mode="philosophy", horizon="long", market="a_share") == "fundamental_deep"
    assert _resolve_research_track(mode="industry_discovery", horizon="medium", market="all") == "fundamental_deep"
    assert _resolve_research_track(mode="target_trading", horizon="long", market="a_share") == "fundamental_deep"
    assert _resolve_research_track(mode="target_trading", horizon="short", market="crypto") == "tactical_momentum"
    assert _resolve_research_track(mode="board_screening", horizon="short", market="a_share") == "tactical_momentum"


def test_mcp_response_parser_json_and_sse():
    j = _parse_mcp_response_body("application/json", '{"jsonrpc":"2.0","id":1,"result":{"tools":[{"name":"search"}]}}')
    assert j["result"]["tools"][0]["name"] == "search"

    sse = _parse_mcp_response_body(
        "text/event-stream",
        'event: message\ndata: {"jsonrpc":"2.0","id":2,"result":{"content":[{"type":"text","text":"ok"}]}}\n\n',
    )
    assert sse["result"]["content"][0]["text"] == "ok"


def test_mcp_url_validation():
    assert validate_external_mcp_url("https://mcp.example.com/rpc") == "https://mcp.example.com/rpc"
    with pytest.raises(ValueError):
        validate_external_mcp_url("ftp://bad.example.com")


def test_skills_crud_and_overlay(client, session):
    # Built-in skills present
    r0 = client.get("/api/agents/skills")
    assert r0.status_code == 200
    names = [s["name"] for s in r0.json()["skills"]]
    assert "earnings-channel-check" in names
    assert "short-term-catalyst-radar" in names

    # Create custom skill for Track A
    r1 = client.post(
        "/api/agents/skills",
        json={
            "name": "battery-supply-chain",
            "description": "锂电产业链碳酸锂与产能核验",
            "markets": ["a_share"],
            "tracks": ["fundamental_deep"],
            "instructions": "- 必须核验碳酸锂现货价与正极加工费趋势。",
            "enabled": True,
        },
    )
    assert r1.status_code == 200
    assert r1.json()["name"] == "battery-supply-chain"

    eff = load_effective_skill_specs(db=session)
    assert "battery-supply-chain" in eff
    track_a = [s.name for s in select_skills_for_market("a_share", research_track="fundamental_deep", db=session)]
    track_b = [s.name for s in select_skills_for_market("a_share", research_track="tactical_momentum", db=session)]
    assert "battery-supply-chain" in track_a
    assert "battery-supply-chain" not in track_b

    # Delete custom skill
    r2 = client.delete("/api/agents/skills/battery-supply-chain")
    assert r2.status_code == 200
    assert r2.json()["deleted"] is True


def test_sync_presets_v5_and_external_mcp_crud(client):
    r_sync = client.post("/api/agents/sync-presets", json={"upgrade_stale": True})
    assert r_sync.status_code == 200
    assert r_sync.json()["total_presets"] == len(ACTIVE_V5_BUILTIN_NAMES)

    r_cat = client.get("/api/agents/catalog")
    assert r_cat.status_code == 200
    assert r_cat.json()["engine"] == "tradingagents_v5_dual_track"
    preset_names = [p["name"] for p in r_cat.json()["presets"]]
    assert "financial_analyst" in preset_names
    assert "field_researcher" in preset_names
    assert "catalyst_tracer" in preset_names
    assert "news_macro" not in preset_names

    # External MCP CRUD
    r_c = client.post(
        "/api/mcp/servers",
        json={
            "name": "demo-mcp",
            "label": "Demo Financial MCP",
            "base_url": "https://mcp.example.com/rpc",
            "api_key": "secret-token-123",
            "enabled": True,
            "auto_attach_tracks": ["fundamental_deep"],
        },
    )
    assert r_c.status_code == 200
    srv = r_c.json()
    assert srv["has_credentials"] is True
    assert "secret-token-123" not in str(srv)

    r_list = client.get("/api/mcp/servers")
    assert r_list.status_code == 200
    assert any(s["name"] == "demo-mcp" for s in r_list.json()["servers"])

    r_del = client.delete(f"/api/mcp/servers/{srv['id']}")
    assert r_del.status_code == 200
