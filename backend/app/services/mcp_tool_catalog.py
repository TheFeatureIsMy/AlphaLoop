"""Two-Plane MCP Tool Catalog — separates Data Plane (OpenBB MCP) from Control Plane (AlphaLoop).

Design rule (P2 #7):
  - ``data_plane`` tools (market quotes, fundamentals, macro calendar, options IV,
    financial news, on-chain) are read-only and may be offloaded to an AGPL-isolated
    OpenBB MCP / HTTP sidecar to retire fragile custom scrapers.
  - ``control_plane`` tools (Overfitting Gate, deterministic sizing, AccountRiskFirewall,
    Nautilus deployments, Polymarket Kelly edge execution, emergency stop) are strictly
    AlphaLoop-owned and NEVER delegated to external MCP servers.
"""
from __future__ import annotations

from typing import Any

from app.services.copilot_mcp_tools import control_mcp_tools_list
from app.services.openbb_client import OpenBBClient, openbb_client
from app.services.research.tool_registry import mcp_tools_list

# Data-plane tools eligible for OpenBB MCP / HTTP offloading when OpenBB is configured
OPENBB_OFFLOADABLE_TOOLS: frozenset[str] = frozenset(
    {
        "get_price_and_technicals",
        "get_realtime_news",
        "openbb_equity_fundamentals",
        "openbb_macro_calendar",
        "openbb_options_iv",
        "openbb_financial_news",
    }
)

OPENBB_STANDARD_DATA_TOOLS: list[dict[str, Any]] = [
    {
        "name": "openbb_equity_fundamentals",
        "description": "[Data Plane / OpenBB] Fetch standardized equity fundamental metrics & ratios.",
        "plane": "data_plane",
        "provider": "openbb_mcp",
    },
    {
        "name": "openbb_macro_calendar",
        "description": "[Data Plane / OpenBB] Fetch upcoming macro calendar events (FOMC, CPI, NFP).",
        "plane": "data_plane",
        "provider": "openbb_mcp",
    },
    {
        "name": "openbb_options_iv",
        "description": "[Data Plane / OpenBB] Fetch options chain implied volatility summary.",
        "plane": "data_plane",
        "provider": "openbb_mcp",
    },
    {
        "name": "openbb_financial_news",
        "description": "[Data Plane / OpenBB] Fetch standardized financial news (replaces legacy scrapers).",
        "plane": "data_plane",
        "provider": "openbb_mcp",
    },
]

ALPHALOOP_CORE_CONTROL_TOOLS: list[dict[str, Any]] = [
    {
        "name": "alphaloop_overfitting_gate_status",
        "description": "[Control Plane / AlphaLoop] Check 6-pillar Overfitting + Cost/Capacity Gate clearance by DSL/artifact hash.",
        "plane": "control_plane",
        "provider": "alphaloop_native",
    },
    {
        "name": "alphaloop_deterministic_opinion_sizer",
        "description": "[Control Plane / AlphaLoop] Sanitize LLM opinion/probability and compute deterministic R-multiple or Polymarket Kelly size.",
        "plane": "control_plane",
        "provider": "alphaloop_native",
    },
    {
        "name": "alphaloop_nautilus_emergency_stop",
        "description": "[Control Plane / AlphaLoop] Engage global AccountRiskFirewall and halt NautilusTrader Sidecar v2.",
        "plane": "control_plane",
        "provider": "alphaloop_native",
    },
]


async def build_two_plane_mcp_catalog(client: OpenBBClient | None = None) -> dict[str, Any]:
    """Build the live two-plane MCP routing catalog + OpenBB sidecar health."""
    obb = client or openbb_client
    obb_health = await obb.health()
    obb_active = bool(obb_health.get("configured"))

    data_plane: list[dict[str, Any]] = []
    for t in mcp_tools_list():
        name = str(t.get("name") or "")
        routed = "openbb_mcp" if (obb_active and name in OPENBB_OFFLOADABLE_TOOLS) else "alphaloop_builtin"
        data_plane.append({
            "name": name,
            "description": t.get("description", ""),
            "plane": "data_plane",
            "active_backend": routed,
            "openbb_offloadable": name in OPENBB_OFFLOADABLE_TOOLS,
        })
    for t in OPENBB_STANDARD_DATA_TOOLS:
        data_plane.append({
            "name": t["name"],
            "description": t["description"],
            "plane": "data_plane",
            "active_backend": "openbb_mcp" if obb_active else "unavailable_openbb_not_configured",
            "openbb_offloadable": True,
        })

    control_plane: list[dict[str, Any]] = []
    for t in control_mcp_tools_list():
        control_plane.append({
            "name": str(t.get("name") or ""),
            "description": t.get("description", ""),
            "plane": "control_plane",
            "active_backend": "alphaloop_native",
            "external_delegation_allowed": False,
        })
    for t in ALPHALOOP_CORE_CONTROL_TOOLS:
        control_plane.append({
            "name": t["name"],
            "description": t["description"],
            "plane": "control_plane",
            "active_backend": "alphaloop_native",
            "external_delegation_allowed": False,
        })

    return {
        "architecture": "two_plane_mcp",
        "openbb": obb_health,
        "summary": {
            "data_plane_count": len(data_plane),
            "control_plane_count": len(control_plane),
            "openbb_offloadable_count": sum(1 for t in data_plane if t["openbb_offloadable"]),
        },
        "data_plane": data_plane,
        "control_plane": control_plane,
    }
