"""AlphaLoop Control Plane MCP Tools & Ops Skills Registry.

Exposes AlphaLoop's portfolio, deployment, strategy DSL, manipulation radar, and risk
firewall controls over the standard MCP JSON-RPC 2.0 server (`POST /api/mcp/rpc`).

CRITICAL SECURITY INVARIANT:
Every mutating Control Plane MCP tool routes strictly through `CopilotControlService`'s
3-tier permission gate (`approve_all` | `balanced` | `full_auto`, defaulting to `balanced`
if omitted), so external Agent CLIs (`antigravity`, `claude-code`, `qoder`) can NEVER bypass
L3 Action Diff confirmation cards or `TenantAuditLog` recording.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.services.copilot_control_service import (
    CopilotControlService,
    PermissionMode,
    PlannedAction,
    RiskTier,
    _match_deployment,
    _scoped_deployments,
    _serialize_deployment_brief,
)
from app.services.risk_rules_service import RiskRulesService

logger = logging.getLogger(__name__)

_SKILLS_DIR = Path(__file__).resolve().parent / "research" / "specs" / "skills"
_OPS_SKILL_NAMES = (
    "alphaloop-strategy-ops",
    "alphaloop-risk-ops",
    "alphaloop-live-triage",
)


def load_ops_skills_metadata() -> list[dict[str, str]]:
    """Read name & description from AlphaLoop operational SKILL.md playbooks."""
    out: list[dict[str, str]] = []
    for skill_name in _OPS_SKILL_NAMES:
        p = _SKILLS_DIR / skill_name / "SKILL.md"
        if not p.is_file():
            continue
        desc = ""
        try:
            text = p.read_text(encoding="utf-8")
            for line in text.splitlines():
                if line.startswith("description:"):
                    desc = line.split(":", 1)[1].strip()
                    break
        except Exception as exc:
            logger.debug("failed reading skill %s: %s", skill_name, exc)
        out.append({"name": skill_name, "description": desc, "path": str(p.relative_to(_SKILLS_DIR.parent.parent.parent.parent))})
    return out


_CONTROL_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "alphaloop_get_portfolio_state",
        "description": "[L1 Read] Return live paper/account equity, PnL, running strategy deployments, risk firewall thresholds, active locks, and pending approvals.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "alphaloop_list_deployments",
        "description": "[L1 Read] List all tenant-scoped StrategyDeployment instances with symbols, timeframe, execution_mode, status, SL/TP, and realized PnL.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "alphaloop_get_risk_rules",
        "description": "[L1 Read] Read effective global risk firewall thresholds (daily/weekly loss limit, max drawdown, consecutive losses) and manual block lock status.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "alphaloop_scan_manipulation_radar",
        "description": "[L1 Read] Run AlphaLoop anti-manipulation radar on a symbol (e.g. BTC/USDT) and return risk score (0-100) and market stage.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Trading pair, e.g. BTC/USDT or SOL/USDT"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "alphaloop_create_strategy_draft",
        "description": "[L2 Write] Create a Rule DSL v2.5 strategy draft and optionally start a Paper deployment. Governed by permission_mode.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "symbol": {"type": "string", "default": "BTC/USDT"},
                "timeframe": {"type": "string", "default": "1h"},
                "stop_loss_pct": {"type": "number", "default": 2.5},
                "take_profit_pct": {"type": "number", "default": 6.0},
                "style": {"type": "string", "enum": ["trend", "mean_reversion"], "default": "trend"},
                "auto_deploy_paper": {"type": "boolean", "default": False},
                "permission_mode": {"type": "string", "enum": ["approve_all", "balanced", "full_auto"], "default": "balanced"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "alphaloop_update_deployment_params",
        "description": "[L2 Paper / L3 Live Write] Update stop_loss_pct, take_profit_pct, risk_per_trade_pct, max_open_positions, or timeframe on a StrategyDeployment. Governed by permission_mode.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "deployment_id": {"type": "integer"},
                "symbol": {"type": "string"},
                "stop_loss_pct": {"type": "number"},
                "take_profit_pct": {"type": "number"},
                "risk_per_trade_pct": {"type": "number"},
                "max_open_positions": {"type": "integer"},
                "timeframe": {"type": "string"},
                "permission_mode": {"type": "string", "enum": ["approve_all", "balanced", "full_auto"], "default": "balanced"},
            },
            "required": [],
        },
    },
    {
        "name": "alphaloop_toggle_deployment",
        "description": "[L2 Paper / L3 Live Write] Switch one or more StrategyDeployments to active, paused, or stopped. Respects LIVE_SMALL_ENABLED and permission_mode.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "deployment_ids": {"type": "array", "items": {"type": "integer"}},
                "symbol": {"type": "string"},
                "target_status": {"type": "string", "enum": ["active", "paused", "stopped"]},
                "permission_mode": {"type": "string", "enum": ["approve_all", "balanced", "full_auto"], "default": "balanced"},
            },
            "required": ["target_status"],
        },
    },
    {
        "name": "alphaloop_update_risk_rules",
        "description": "[L3 Write] Update global tenant risk thresholds (daily_loss_limit, weekly_loss_limit, max_drawdown, consecutive_losses_limit). Requires confirmation in approve_all/balanced modes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "daily_loss_limit": {"type": "number"},
                "weekly_loss_limit": {"type": "number"},
                "max_drawdown": {"type": "number"},
                "consecutive_losses_limit": {"type": "integer"},
                "permission_mode": {"type": "string", "enum": ["approve_all", "balanced", "full_auto"], "default": "balanced"},
            },
            "required": [],
        },
    },
    {
        "name": "alphaloop_toggle_block_new_entries",
        "description": "[L3 Write] Activate or deactivate persistent manual block on new entries in AccountRiskFirewall. Requires confirmation in approve_all/balanced modes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "block": {"type": "boolean"},
                "reason": {"type": "string"},
                "permission_mode": {"type": "string", "enum": ["approve_all", "balanced", "full_auto"], "default": "balanced"},
            },
            "required": ["block"],
        },
    },
    {
        "name": "alphaloop_trigger_emergency_stop",
        "description": "[L3 Write] Pause all active strategy deployments and lock new entries immediately. Requires confirmation in approve_all/balanced modes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string"},
                "permission_mode": {"type": "string", "enum": ["approve_all", "balanced", "full_auto"], "default": "balanced"},
            },
            "required": [],
        },
    },
]

_CONTROL_TOOL_NAMES = {t["name"] for t in _CONTROL_TOOL_SPECS}


def control_mcp_tools_list() -> list[dict[str, Any]]:
    """Return MCP tool definitions for the AlphaLoop Control Plane."""
    return list(_CONTROL_TOOL_SPECS)


def is_control_mcp_tool(tool_name: str) -> bool:
    return tool_name in _CONTROL_TOOL_NAMES


def _parse_permission_mode(raw: Any) -> PermissionMode:
    if raw in ("approve_all", "balanced", "full_auto"):
        return raw
    return "balanced"


async def execute_control_mcp_tool(
    tool_name: str,
    arguments: dict[str, Any],
    db: Session,
    tenant_id: int | None,
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    """Execute or stage an AlphaLoop Control Plane MCP tool under strict permission gating."""
    svc = CopilotControlService()
    perm = _parse_permission_mode(arguments.get("permission_mode"))

    # ── L1 Read-Only Tools ──
    if tool_name == "alphaloop_get_portfolio_state":
        st = await svc.get_state(db, tenant_id)
        return {"ok": True, "tier": "L1", "summary": "Portfolio & risk state loaded", "data": st}

    if tool_name == "alphaloop_list_deployments":
        deps = _scoped_deployments(db, tenant_id)
        items = [_serialize_deployment_brief(d) for d in deps]
        return {
            "ok": True,
            "tier": "L1",
            "summary": f"Found {len(items)} strategy deployments",
            "data": {"deployments": items, "total": len(items)},
        }

    if tool_name == "alphaloop_get_risk_rules":
        st = await svc.get_state(db, tenant_id)
        return {"ok": True, "tier": "L1", "summary": "Effective risk rules loaded", "data": st["risk_summary"]}

    if tool_name == "alphaloop_scan_manipulation_radar":
        sym = str(arguments.get("symbol") or "BTC/USDT")
        res = await svc._execute_action(
            "query_manipulation_radar",
            {"symbol": sym},
            db,
            tenant_id,
            actor_user_id,
            perm,
        )
        return {"ok": bool(res.get("ok")), "tier": "L1", "summary": res.get("message", ""), "data": res.get("data", {})}

    # ── L2 / L3 Mutating Tools (Strictly Gated via CopilotControlService) ──
    if tool_name == "alphaloop_create_strategy_draft":
        symbol = str(arguments.get("symbol") or "BTC/USDT")
        tf = str(arguments.get("timeframe") or "1h")
        sl = float(arguments.get("stop_loss_pct") or 2.5)
        tp = float(arguments.get("take_profit_pct") or 6.0)
        style = str(arguments.get("style") or "trend")
        auto_deploy = bool(arguments.get("auto_deploy_paper", False))
        base = symbol.split("/")[0]
        name = str(arguments.get("name") or f"MCP {base} {style} ({tf})")
        plan = PlannedAction(
            action_type="create_strategy_draft",
            title=f"生成量化策略：{name}",
            tier="L2",
            summary=f"基于 {symbol} ({tf}) 生成 Rule DSL v2.5 策略（止损 -{sl}% / 止盈 +{tp}%）。",
            params={
                "name": name,
                "symbol": symbol,
                "timeframe": tf,
                "stop_loss_pct": sl,
                "take_profit_pct": tp,
                "style": style,
                "auto_deploy_paper": auto_deploy,
            },
            diff=[
                {"field": "策略名称", "before": "无", "after": name},
                {"field": "标的 / 周期", "before": "-", "after": f"{symbol} · {tf}"},
                {"field": "止损 / 止盈", "before": "-", "after": f"-{sl}% / +{tp}%"},
            ],
            manual_route="/factory",
            invalidates=["strategies", "execution"],
        )
        return await svc.stage_or_execute_planned(plan, perm, db, tenant_id, actor_user_id)

    if tool_name == "alphaloop_update_deployment_params":
        deps = _scoped_deployments(db, tenant_id)
        dep_id = arguments.get("deployment_id")
        target = _match_deployment(
            deps,
            deployment_id=int(dep_id) if dep_id is not None else None,
            symbol_hint=str(arguments.get("symbol")) if arguments.get("symbol") else None,
        )
        if target is None:
            return {"error": "No matching StrategyDeployment found"}
        updates: dict[str, Any] = {"deployment_id": target.id}
        diff: list[dict[str, Any]] = []
        for f, label in (
            ("stop_loss_pct", "止损(%)"),
            ("take_profit_pct", "止盈(%)"),
            ("risk_per_trade_pct", "单笔风险(%)"),
            ("max_open_positions", "最大持仓数"),
            ("timeframe", "K线周期"),
        ):
            if arguments.get(f) is not None:
                before_v = getattr(target, f)
                updates[f] = arguments[f]
                diff.append({"field": f"{target.name} · {label}", "before": str(before_v), "after": str(arguments[f])})
        if not diff:
            return {"error": "No updatable parameters provided"}
        tier: RiskTier = "L3" if target.execution_mode == "live" else "L2"
        plan = PlannedAction(
            action_type="update_deployment_params",
            title=f"调整策略参数：{target.name}",
            tier=tier,
            summary=f"更新策略部署 #{target.id} ({target.execution_mode}) 运行参数。",
            params=updates,
            diff=diff,
            manual_route="/factory",
            invalidates=["execution", "strategies"],
        )
        return await svc.stage_or_execute_planned(plan, perm, db, tenant_id, actor_user_id)

    if tool_name == "alphaloop_toggle_deployment":
        deps = _scoped_deployments(db, tenant_id)
        target_status = str(arguments.get("target_status") or "paused")
        raw_ids = arguments.get("deployment_ids")
        if isinstance(raw_ids, list) and raw_ids:
            id_set = {int(i) for i in raw_ids}
            targets = [d for d in deps if d.id in id_set]
        else:
            one = _match_deployment(
                deps,
                symbol_hint=str(arguments.get("symbol")) if arguments.get("symbol") else None,
            )
            targets = [one] if one is not None else []
        if not targets:
            return {"error": "No matching StrategyDeployment found"}
        tier = "L3" if any(d.execution_mode == "live" for d in targets) else "L2"
        plan = PlannedAction(
            action_type="toggle_deployment",
            title=f"切换策略状态为 {target_status}（{len(targets)} 个）",
            tier=tier,
            summary=f"将 {', '.join(d.name for d in targets[:3])} 状态切换为 {target_status}。",
            params={"deployment_ids": [d.id for d in targets], "target_status": target_status},
            diff=[{"field": d.name, "before": d.status, "after": target_status} for d in targets[:5]],
            manual_route="/",
            invalidates=["execution", "overview"],
        )
        return await svc.stage_or_execute_planned(plan, perm, db, tenant_id, actor_user_id)

    if tool_name == "alphaloop_update_risk_rules":
        rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
        updates = {}
        diff = []
        for f, label in (
            ("daily_loss_limit", "单日最大亏损(%)"),
            ("weekly_loss_limit", "每周最大亏损(%)"),
            ("max_drawdown", "账户最大回撤(%)"),
            ("consecutive_losses_limit", "连续亏损熔断笔数"),
        ):
            if arguments.get(f) is not None:
                updates[f] = arguments[f]
                diff.append({"field": label, "before": str(getattr(rules, f)), "after": str(arguments[f])})
        if not updates:
            return {"error": "No risk rule fields provided"}
        plan = PlannedAction(
            action_type="update_risk_rules",
            title="调整全局账户风控红线",
            tier="L3",
            summary="通过 Control MCP 更新租户级风控阈值。",
            params=updates,
            diff=diff,
            manual_route="/risk",
            invalidates=["risk", "overview"],
        )
        return await svc.stage_or_execute_planned(plan, perm, db, tenant_id, actor_user_id)

    if tool_name == "alphaloop_toggle_block_new_entries":
        want_block = bool(arguments.get("block", True))
        reason = str(arguments.get("reason") or "mcp_control")
        plan = PlannedAction(
            action_type="toggle_block_new_entries",
            title="开启账户「禁止开新仓」防火墙" if want_block else "解除账户「禁止开新仓」锁定",
            tier="L3",
            summary="切换 AccountRiskFirewall 持久化手动禁开仓状态。",
            params={"block": want_block, "reason": reason},
            diff=[{"field": "新开仓许可", "before": "允许" if want_block else "已禁止", "after": "已禁止" if want_block else "允许"}],
            manual_route="/risk",
            invalidates=["risk", "overview"],
        )
        return await svc.stage_or_execute_planned(plan, perm, db, tenant_id, actor_user_id)

    if tool_name == "alphaloop_trigger_emergency_stop":
        deps = _scoped_deployments(db, tenant_id)
        active_cnt = sum(1 for d in deps if d.status == "active")
        plan = PlannedAction(
            action_type="trigger_emergency_stop",
            title="触发全局紧急停止与风控锁定",
            tier="L3",
            summary=f"立即暂停全部 {active_cnt} 个在跑策略并锁定账户禁止开新仓。",
            params={"reason": str(arguments.get("reason") or "mcp_emergency_stop")},
            diff=[
                {"field": "在跑策略数", "before": str(active_cnt), "after": "0 (全部暂停)"},
                {"field": "账户新开仓", "before": "允许", "after": "已锁定禁止"},
            ],
            manual_route="/risk",
            invalidates=["execution", "risk", "overview"],
        )
        return await svc.stage_or_execute_planned(plan, perm, db, tenant_id, actor_user_id)

    return {"error": f"Unknown control MCP tool: {tool_name}"}
