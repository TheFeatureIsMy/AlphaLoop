"""AI Copilot Control Plane Service — Permission-gated app control for Lite/Pro AlphaLoop.

Allows the AI assistant to inspect live portfolio/strategy/risk state (L1),
generate/tune strategies and toggle Paper deployments (L2), and propose or execute
live trading / risk firewall mutations (L3) governed by the user's selected
`permission_mode`:
  - `approve_all`: All mutating actions (L2 & L3) require explicit Action Diff confirmation.
  - `balanced` (default): L1 & L2 auto-execute; L3 requires confirmation.
  - `full_auto`: L1, L2 & L3 execute immediately (still bounded by system safety gates).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.config import settings
from app.domain.risk import RiskPolicy, RiskPolicyVersion
from app.domain.strategy import StrategyV2, StrategyVersion
from app.models.v3_execution import StrategyDeployment
from app.repositories.strategy_repository import StrategyRepository
from app.services.account_risk_firewall import AccountRiskFirewall, policy_from_rules
from app.services.dsl_hasher import compute_dsl_hash
from app.services.providers.categories.cex.paper import PaperBrokerService
from app.services.risk_rules_service import RiskRulesService
from app.services.tenant_audit import record_tenant_audit
from app.utils import hash_string

logger = logging.getLogger(__name__)

PermissionMode = Literal["approve_all", "balanced", "full_auto"]
CopilotEngine = Literal["auto", "antigravity", "claude-code", "qoder", "native"]
RiskTier = Literal["L1", "L2", "L3"]

_ACTION_TO_MCP_TOOL: dict[str, str] = {
    "query_portfolio_overview": "alphaloop_get_portfolio_state",
    "query_manipulation_radar": "alphaloop_scan_manipulation_radar",
    "create_strategy_draft": "alphaloop_create_strategy_draft",
    "update_deployment_params": "alphaloop_update_deployment_params",
    "toggle_deployment": "alphaloop_toggle_deployment",
    "update_risk_rules": "alphaloop_update_risk_rules",
    "toggle_block_new_entries": "alphaloop_toggle_block_new_entries",
    "trigger_emergency_stop": "alphaloop_trigger_emergency_stop",
}

_ACTION_TO_SKILL: dict[str, str] = {
    "query_portfolio_overview": "alphaloop-live-triage",
    "query_manipulation_radar": "alphaloop-live-triage",
    "create_strategy_draft": "alphaloop-strategy-ops",
    "update_deployment_params": "alphaloop-strategy-ops",
    "toggle_deployment": "alphaloop-strategy-ops",
    "update_risk_rules": "alphaloop-risk-ops",
    "toggle_block_new_entries": "alphaloop-risk-ops",
    "trigger_emergency_stop": "alphaloop-risk-ops",
}

_PENDING_TTL_SECONDS = 900.0
_PENDING_LOCK = threading.Lock()
_PENDING_ACTIONS: dict[str, dict[str, Any]] = {}


def clear_pending_actions() -> None:
    """Test helper to clear in-memory pending copilot actions."""
    with _PENDING_LOCK:
        _PENDING_ACTIONS.clear()


def _prune_expired_locked(now: float) -> None:
    expired = [k for k, v in _PENDING_ACTIONS.items() if now - float(v.get("created_ts", 0)) > _PENDING_TTL_SECONDS]
    for k in expired:
        _PENDING_ACTIONS.pop(k, None)


def _needs_confirmation(tier: RiskTier, permission_mode: PermissionMode) -> bool:
    if tier == "L1":
        return False
    if permission_mode == "approve_all":
        return True
    if permission_mode == "balanced":
        return tier == "L3"
    # full_auto executes L1/L2/L3 directly (subject to hard system gates)
    return False


def _scoped_deployments(db: Session, tenant_id: int | None) -> list[StrategyDeployment]:
    q = db.query(StrategyDeployment)
    if tenant_id is None:
        q = q.filter(StrategyDeployment.tenant_id.is_(None))
    else:
        q = q.filter(StrategyDeployment.tenant_id == tenant_id)
    return q.order_by(StrategyDeployment.id.desc()).all()


def _serialize_deployment_brief(d: StrategyDeployment) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "symbols": list(d.symbols or []),
        "timeframe": d.timeframe,
        "broker_provider": d.broker_provider,
        "execution_mode": d.execution_mode,
        "status": d.status,
        "capital_budget": float(d.capital_budget or 0),
        "risk_per_trade_pct": float(d.risk_per_trade_pct or 1.0),
        "max_open_positions": int(d.max_open_positions or 3),
        "stop_loss_pct": float(d.stop_loss_pct or 3.0),
        "take_profit_pct": float(d.take_profit_pct or 6.0),
        "realized_pnl": float(d.realized_pnl or 0),
        "total_orders": int(d.total_orders or 0),
    }


def _match_deployment(
    deployments: list[StrategyDeployment],
    deployment_id: int | None = None,
    name_hint: str | None = None,
    symbol_hint: str | None = None,
) -> StrategyDeployment | None:
    if deployment_id is not None:
        for d in deployments:
            if d.id == deployment_id:
                return d
    if name_hint:
        low = name_hint.strip().lower()
        for d in deployments:
            if low in (d.name or "").lower():
                return d
    if symbol_hint:
        sym_up = symbol_hint.strip().upper().replace("/USDT", "")
        for d in deployments:
            syms = [str(s).upper() for s in (d.symbols or [])]
            if any(sym_up in s for s in syms):
                return d
    # Default to first active deployment, else most recent
    for d in deployments:
        if d.status == "active":
            return d
    return deployments[0] if deployments else None


def _extract_symbol_hint(text: str) -> str | None:
    m = re.search(r"\b([A-Z]{2,6}/USDT)\b", text.upper())
    if m:
        return m.group(1)
    for coin in ("BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "AVAX", "SUI", "ARB", "JUP", "WIF", "PEPE", "NVDA", "AAPL", "TSLA", "SPY", "QQQ"):
        if re.search(rf"(?<![A-Za-z0-9]){coin}(?![A-Za-z0-9])", text.upper()):
            if coin in ("NVDA", "AAPL", "TSLA", "SPY", "QQQ"):
                return coin
            return f"{coin}/USDT"
    m_cn = re.search(r"\b(\d{6}\.(?:SH|SZ|BJ)|\d{5}\.HK)\b", text.upper())
    if m_cn:
        return m_cn.group(1)
    return None


def _extract_timeframe_hint(text: str) -> str | None:
    m = re.search(r"\b(1m|5m|15m|30m|1h|2h|4h|1d|1w)\b", text, re.IGNORECASE)
    if m:
        return m.group(1).lower()
    if "日线" in text:
        return "1d"
    if "4小时" in text:
        return "4h"
    if "1小时" in text or "小时线" in text:
        return "1h"
    if "15分钟" in text:
        return "15m"
    return None


def _extract_float_after(text: str, pattern: str) -> float | None:
    m = re.search(pattern, text, re.IGNORECASE)
    if not m:
        return None
    try:
        return float(m.group(1))
    except (TypeError, ValueError):
        return None


def _build_default_dsl(symbol: str, timeframe: str, stop_loss_pct: float, take_profit_pct: float, style: str) -> dict[str, Any]:
    if style == "mean_reversion":
        entry_rules = [
            {"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 32},
        ]
        exit_rules = [
            {"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 68},
        ]
    else:
        entry_rules = [
            {"type": "indicator_cross", "fast": {"indicator": "ema", "params": {"period": 12}}, "slow": {"indicator": "ema", "params": {"period": 26}}, "direction": "above"},
            {"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 52},
        ]
        exit_rules = [
            {"type": "indicator_cross", "fast": {"indicator": "ema", "params": {"period": 12}}, "slow": {"indicator": "ema", "params": {"period": 26}}, "direction": "below"},
        ]
    return {
        "schema_version": "2.5",
        "timeframe": timeframe,
        "symbols": [symbol],
        "entry": {"logic": "AND", "rules": entry_rules},
        "exit": {"logic": "OR", "rules": exit_rules},
        "risk": {
            "stoploss": -round(stop_loss_pct / 100.0, 4),
            "take_profit": round(take_profit_pct / 100.0, 4),
            "max_open_trades": 3,
            "position_pct": 0.15,
        },
    }


def _audit(
    db: Session,
    tenant_id: int | None,
    actor_user_id: int | None,
    action_type: str,
    detail: dict[str, Any],
) -> None:
    if tenant_id is None:
        return
    try:
        record_tenant_audit(
            db,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=f"copilot.{action_type}",
            detail=detail,
        )
    except Exception as exc:
        logger.debug("copilot audit skipped: %s", exc)


@dataclass
class PlannedAction:
    action_type: str
    title: str
    tier: RiskTier
    summary: str
    params: dict[str, Any] = field(default_factory=dict)
    diff: list[dict[str, Any]] = field(default_factory=list)
    manual_route: str = "/"
    invalidates: list[str] = field(default_factory=list)


class CopilotControlService:
    """Plans, gates, confirms, and executes real AlphaLoop app control actions."""

    async def get_state(self, db: Session, tenant_id: int | None) -> dict[str, Any]:
        deployments = _scoped_deployments(db, tenant_id)
        active_cnt = sum(1 for d in deployments if d.status == "active")
        paused_cnt = sum(1 for d in deployments if d.status == "paused")

        rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
        policy = policy_from_rules(rules)
        locks = AccountRiskFirewall.current_locks(tenant_id=tenant_id)

        paper_acct = await PaperBrokerService().get_account_summary(db, tenant_id=tenant_id)
        now = time.time()
        with _PENDING_LOCK:
            _prune_expired_locked(now)
            pending = [
                self._public_pending(v)
                for v in _PENDING_ACTIONS.values()
                if v.get("tenant_id") == tenant_id
            ]

        from app.services.agent_runtime.factory import runtime_status
        from app.services.antigravity_auth_service import AntigravityAuthService
        from app.services.copilot_mcp_tools import control_mcp_tools_list, load_ops_skills_metadata
        from app.services.research.tool_registry import mcp_tools_list

        import asyncio

        engines = runtime_status(skip_antigravity=True)
        agy_status = await asyncio.to_thread(AntigravityAuthService().get_status, db, tenant_id)
        engines["antigravity"] = {
            "available": agy_status["available"],
            "installed": agy_status["installed"],
            "authenticated": agy_status["authenticated"],
            "persisted_in_db": agy_status["persisted_in_db"],
            "reason": agy_status["reason"],
        }

        return {
            "deployments_summary": {
                "total": len(deployments),
                "active": active_cnt,
                "paused": paused_cnt,
                "items": [_serialize_deployment_brief(d) for d in deployments[:12]],
            },
            "paper_account": {
                "equity": float(paper_acct.get("equity", 0.0)),
                "total_pnl": float(paper_acct.get("total_pnl", 0.0)),
                "realized_pnl": float(paper_acct.get("realized_pnl", 0.0)),
                "unrealized_pnl": float(paper_acct.get("unrealized_pnl", 0.0)),
                "open_count": int(paper_acct.get("open_count", 0)),
                "pending_count": int(paper_acct.get("pending_count", 0)),
                "win_rate_pct": paper_acct.get("win_rate_pct"),
            },
            "risk_summary": {
                # The limits the firewall enforces, not the raw stored ones: a stored
                # threshold of 0 or less is substituted by the DSL default.
                "daily_loss_limit": round(policy.max_daily_loss * 100, 6),
                "weekly_loss_limit": round(policy.max_weekly_loss * 100, 6),
                "max_drawdown": rules.max_drawdown,
                "consecutive_losses_limit": policy.max_consecutive_losses,
                "kill_switch_active": rules.kill_switch_active,
                "active_locks": locks,
                "new_entries_blocked": len(locks) > 0,
            },
            "pending_actions": pending,
            "live_small_enabled": bool(settings.live_small_enabled),
            "engines": engines,
            "antigravity_auth": agy_status,
            "mcp_tools_count": len(mcp_tools_list()) + len(control_mcp_tools_list()),
            "ops_skills": load_ops_skills_metadata(),
        }

    def _public_pending(self, rec: dict[str, Any]) -> dict[str, Any]:
        return {
            "action_id": rec["action_id"],
            "action_type": rec["action_type"],
            "title": rec["title"],
            "tier": rec["tier"],
            "summary": rec["summary"],
            "params": rec["params"],
            "diff": rec["diff"],
            "manual_route": rec["manual_route"],
            "status": "pending_confirmation",
            "created_at": rec["created_at"],
        }

    def _plan_from_message(
        self,
        message: str,
        db: Session,
        tenant_id: int | None,
        account_mode: str,
    ) -> list[PlannedAction]:
        msg = message.strip()
        low = msg.lower()
        deployments = _scoped_deployments(db, tenant_id)
        sym = _extract_symbol_hint(msg)
        tf = _extract_timeframe_hint(msg)

        # 1. Emergency stop (L3)
        if any(k in msg for k in ("紧急停止", "一键熔断", "全部平仓并停止", "emergency stop", "kill switch")):
            active_ids = [d.id for d in deployments if d.status == "active"]
            return [
                PlannedAction(
                    action_type="trigger_emergency_stop",
                    title="触发全局紧急停止与风控锁定",
                    tier="L3",
                    summary=f"将立即暂停全部 {len(active_ids)} 个在跑策略，并锁定账户禁止开新仓。",
                    params={"reason": msg[:120]},
                    diff=[
                        {"field": "在跑策略数", "before": str(len(active_ids)), "after": "0 (全部暂停)"},
                        {"field": "账户新开仓", "before": "允许", "after": "已锁定禁止"},
                    ],
                    manual_route="/risk",
                    invalidates=["execution", "risk", "overview"],
                )
            ]

        # 2. Manual block / unblock new entries (L3)
        if any(k in msg for k in ("禁止开新仓", "暂停开新仓", "禁止新开仓", "锁定开仓", "block new entries")):
            return [
                PlannedAction(
                    action_type="toggle_block_new_entries",
                    title="开启账户「禁止开新仓」防火墙",
                    tier="L3",
                    summary="开启持久化禁止开新仓保护（不影响现有持仓止损与平仓）。",
                    params={"block": True, "reason": msg[:120]},
                    diff=[{"field": "新开仓许可", "before": "允许", "after": "已禁止 (Manual Block)"}],
                    manual_route="/risk",
                    invalidates=["risk", "overview"],
                )
            ]
        if any(k in msg for k in ("解除禁开仓", "恢复开新仓", "允许开新仓", "解除开仓锁", "unblock")):
            return [
                PlannedAction(
                    action_type="toggle_block_new_entries",
                    title="解除账户「禁止开新仓」锁定",
                    tier="L3",
                    summary="解除手动开仓拦截，恢复策略正常入场。",
                    params={"block": False, "reason": "copilot_unblock"},
                    diff=[{"field": "新开仓许可", "before": "已禁止", "after": "恢复允许"}],
                    manual_route="/risk",
                    invalidates=["risk", "overview"],
                )
            ]

        # 3. Update global risk rules (L3)
        if any(k in msg for k in ("日亏", "单日最大亏损", "周亏", "最大回撤", "连亏", "风控红线", "风控规则")):
            rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
            updates: dict[str, Any] = {}
            diff: list[dict[str, Any]] = []

            daily = _extract_float_after(msg, r"(?:日亏|单日(?:最大)?亏损)[^\d]{0,8}(\d+(?:\.\d+)?)")
            weekly = _extract_float_after(msg, r"(?:周亏|每周(?:最大)?亏损)[^\d]{0,8}(\d+(?:\.\d+)?)")
            max_dd = _extract_float_after(msg, r"(?:最大)?回撤[^\d]{0,8}(\d+(?:\.\d+)?)")
            consec = _extract_float_after(msg, r"连亏[^\d]{0,8}(\d+)")

            if daily is not None:
                updates["daily_loss_limit"] = daily
                diff.append({"field": "单日最大亏损(%)", "before": f"{rules.daily_loss_limit:.1f}%", "after": f"{daily:.1f}%"})
            if weekly is not None:
                updates["weekly_loss_limit"] = weekly
                diff.append({"field": "每周最大亏损(%)", "before": f"{rules.weekly_loss_limit:.1f}%", "after": f"{weekly:.1f}%"})
            if max_dd is not None:
                updates["max_drawdown"] = max_dd
                diff.append({"field": "账户最大回撤(%)", "before": f"{rules.max_drawdown:.1f}%", "after": f"{max_dd:.1f}%"})
            if consec is not None:
                updates["consecutive_losses_limit"] = int(consec)
                diff.append({"field": "连续亏损熔断笔数", "before": str(rules.consecutive_losses_limit), "after": str(int(consec))})

            if updates:
                return [
                    PlannedAction(
                        action_type="update_risk_rules",
                        title="调整全局账户风控红线",
                        tier="L3",
                        summary="更新租户级风控策略阈值，立即同步到风控中心与防火墙。",
                        params=updates,
                        diff=diff,
                        manual_route="/risk",
                        invalidates=["risk", "overview"],
                    )
                ]

        # 4. Generate / create a new strategy (L2)
        if any(k in msg for k in ("生成策略", "新建策略", "创建策略", "写一个策略", "做一个策略", "帮我建一个", "create strategy", "generate strategy")) or (
            ("生成" in msg or "创建" in msg or "新建" in msg) and "策略" in msg
        ):
            target_sym = sym or "BTC/USDT"
            target_tf = tf or "1h"
            sl = _extract_float_after(msg, r"止损[^\d]{0,8}(\d+(?:\.\d+)?)") or 2.5
            tp = _extract_float_after(msg, r"止盈[^\d]{0,8}(\d+(?:\.\d+)?)") or 6.0
            style = "mean_reversion" if any(k in msg for k in ("均值回归", "反转", "超卖", "震荡", "rsi")) else "trend"
            style_cn = "均值回归" if style == "mean_reversion" else "趋势突破"
            base_coin = target_sym.split("/")[0]
            strat_name = f"AI {base_coin} {style_cn} ({target_tf})"
            auto_deploy = any(k in msg for k in ("并开启", "并启动", "跑模拟盘", "部署模拟盘", "直接运行"))
            return [
                PlannedAction(
                    action_type="create_strategy_draft",
                    title=f"生成量化策略：{strat_name}",
                    tier="L2",
                    summary=f"基于 {target_sym} ({target_tf}) 生成 Rule DSL v2.5 策略草稿（止损 {sl}% / 止盈 {tp}%）"
                    + ("，并同步创建 Paper 模拟盘部署。" if auto_deploy else "，可在策略工坊一键回测或手动微调。"),
                    params={
                        "name": strat_name,
                        "symbol": target_sym,
                        "timeframe": target_tf,
                        "stop_loss_pct": sl,
                        "take_profit_pct": tp,
                        "style": style,
                        "auto_deploy_paper": auto_deploy,
                    },
                    diff=[
                        {"field": "策略名称", "before": "无", "after": strat_name},
                        {"field": "标的 / 周期", "before": "-", "after": f"{target_sym} · {target_tf}"},
                        {"field": "止损 / 止盈", "before": "-", "after": f"-{sl}% / +{tp}%"},
                    ],
                    manual_route="/factory",
                    invalidates=["strategies", "execution"],
                )
            ]

        # 5. Update running deployment parameters (L2)
        if any(k in msg for k in ("止损", "止盈", "单笔风险", "仓位", "最大持仓", "调整策略", "修改策略", "参数", "周期")):
            target = _match_deployment(deployments, symbol_hint=sym)
            if target is not None:
                sl = _extract_float_after(msg, r"止损[^\d]{0,8}(\d+(?:\.\d+)?)")
                tp = _extract_float_after(msg, r"止盈[^\d]{0,8}(\d+(?:\.\d+)?)")
                risk_pct = _extract_float_after(msg, r"(?:单笔风险|仓位|风险比例)[^\d]{0,8}(\d+(?:\.\d+)?)")
                max_pos = _extract_float_after(msg, r"(?:最大持仓|最多同时持有)[^\d]{0,8}(\d+)")
                updates: dict[str, Any] = {"deployment_id": target.id}
                diff: list[dict[str, Any]] = []
                if sl is not None:
                    updates["stop_loss_pct"] = sl
                    diff.append({"field": f"{target.name} · 止损(%)", "before": f"{target.stop_loss_pct:.1f}%", "after": f"{sl:.1f}%"})
                if tp is not None:
                    updates["take_profit_pct"] = tp
                    diff.append({"field": f"{target.name} · 止盈(%)", "before": f"{target.take_profit_pct:.1f}%", "after": f"{tp:.1f}%"})
                if risk_pct is not None:
                    clamped = max(0.2, min(15.0, risk_pct))
                    updates["risk_per_trade_pct"] = clamped
                    diff.append({"field": f"{target.name} · 单笔风险(%)", "before": f"{target.risk_per_trade_pct:.1f}%", "after": f"{clamped:.1f}%"})
                if max_pos is not None:
                    updates["max_open_positions"] = max(1, min(20, int(max_pos)))
                    diff.append({"field": f"{target.name} · 最大持仓数", "before": str(target.max_open_positions), "after": str(int(max_pos))})
                if tf is not None and tf != target.timeframe:
                    updates["timeframe"] = tf
                    diff.append({"field": f"{target.name} · K线周期", "before": target.timeframe, "after": tf})
                if diff:
                    tier: RiskTier = "L3" if target.execution_mode == "live" else "L2"
                    return [
                        PlannedAction(
                            action_type="update_deployment_params",
                            title=f"调整策略参数：{target.name}",
                            tier=tier,
                            summary=f"更新策略部署 #{target.id} ({target.execution_mode}) 的运行参数。",
                            params=updates,
                            diff=diff,
                            manual_route="/factory",
                            invalidates=["execution", "strategies"],
                        )
                    ]

        # 6. Start / Resume / Pause / Stop strategy deployment (L2 for paper, L3 for live)
        has_target_noun = any(n in msg for n in ("策略", "模拟盘", "实盘", "部署", "strategy")) or sym is not None
        want_pause = (
            any(k in msg for k in ("暂停", "关闭", "停止", "停掉", "关掉", "pause", "stop"))
            and has_target_noun
        )
        want_start = (
            any(k in msg for k in ("开启", "启动", "恢复", "打开", "跑起来", "resume", "start"))
            and has_target_noun
        )
        if want_pause or want_start:
            apply_all = any(k in msg for k in ("全部", "所有", "all"))
            target_status = "paused" if want_pause else "active"
            if apply_all:
                targets = [d for d in deployments if d.status != target_status]
            else:
                one = _match_deployment(deployments, symbol_hint=sym)
                targets = [one] if one is not None else []
            if targets:
                has_live = any(d.execution_mode == "live" for d in targets) or ("实盘" in msg)
                tier = "L3" if has_live else "L2"
                verb = "暂停" if want_pause else "开启"
                return [
                    PlannedAction(
                        action_type="toggle_deployment",
                        title=f"{verb}策略部署（{len(targets)} 个）",
                        tier=tier,
                        summary=f"将 {', '.join(d.name for d in targets[:3])} 状态切换为 {target_status}。",
                        params={
                            "deployment_ids": [d.id for d in targets],
                            "target_status": target_status,
                        },
                        diff=[
                            {"field": d.name, "before": f"{d.status} ({d.execution_mode})", "after": f"{target_status} ({d.execution_mode})"}
                            for d in targets[:5]
                        ],
                        manual_route="/",
                        invalidates=["execution", "overview"],
                    )
                ]

        # 7. Manipulation radar inquiry from Lite mode (L1)
        if any(k in msg for k in ("识庄", "洗盘", "拉盘", "出货", "庄家", "操纵", "雷达", "rug")):
            return [
                PlannedAction(
                    action_type="query_manipulation_radar",
                    title=f"识庄雷达体检：{sym or 'BTC/USDT'}",
                    tier="L1",
                    summary="后台调用 Pro 级识庄雷达工具并返回精简结论。",
                    params={"symbol": sym or "BTC/USDT"},
                    manual_route="/radar",
                )
            ]

        # 8. Default L1: live portfolio + strategies + risk overview
        return [
            PlannedAction(
                action_type="query_portfolio_overview",
                title="查询实时收益、在跑策略与风控状态",
                tier="L1",
                summary="汇总当前账户净值、在跑策略、持仓/挂单数量与风控防线状态。",
                params={"account_mode": account_mode, "query": msg},
                manual_route="/",
            )
        ]

    async def _execute_action(
        self,
        action_type: str,
        params: dict[str, Any],
        db: Session,
        tenant_id: int | None,
        actor_user_id: int | None,
        permission_mode: PermissionMode,
    ) -> dict[str, Any]:
        if action_type == "query_portfolio_overview":
            st = await self.get_state(db, tenant_id)
            pa = st["paper_account"]
            ds = st["deployments_summary"]
            rs = st["risk_summary"]
            return {
                "ok": True,
                "card_type": "portfolio_overview",
                "message": (
                    f"当前模拟盘总权益 ${pa['equity']:,.2f}（总盈亏 {pa['total_pnl']:+,.2f}，未实现 {pa['unrealized_pnl']:+,.2f}），"
                    f"持仓 {pa['open_count']} 笔、挂单 {pa['pending_count']} 笔；"
                    f"托管策略共 {ds['total']} 个（运行中 {ds['active']} / 暂停 {ds['paused']}）；"
                    f"风控防线：单日亏损上限 {rs['daily_loss_limit']:.1f}%，最大回撤上限 {rs['max_drawdown']:.1f}%，"
                    f"新开仓状态：{'已锁定禁止' if rs['new_entries_blocked'] else '正常允许'}。"
                ),
                "data": st,
            }

        if action_type == "query_manipulation_radar":
            sym = str(params.get("symbol") or "BTC/USDT")
            try:
                from app.services.manipulation.radar_service import build_live_radar_service
                svc = build_live_radar_service(db, tenant_id=tenant_id)
                res = svc.scan_symbol(sym, "1h")
                score = float(getattr(res, "score", 0.0) or 0.0)
                stage = str(getattr(res, "stage", "normal") or "normal")
                risk_label = "高风险" if score >= 65 else ("中度关注" if score >= 35 else "低风险")
                return {
                    "ok": True,
                    "card_type": "radar_summary",
                    "message": f"已完成 {sym} (1h) 识庄雷达扫描：综合操纵风险分 {score:.1f}/100（{risk_label}），阶段判定：{stage}。如需查看逐根 K 线筹码回放，可一键切至 Pro 版全景雷达。",
                    "data": {"symbol": sym, "score": score, "stage": stage, "risk_label": risk_label, "pro_route": "/radar"},
                }
            except Exception as exc:
                return {
                    "ok": True,
                    "card_type": "radar_summary",
                    "message": f"已尝试扫描 {sym} 识庄雷达，当前实时行情源暂不可达（{type(exc).__name__}）。你可切换至 Pro 版「全景雷达」查看缓存案例。",
                    "data": {"symbol": sym, "error": type(exc).__name__, "pro_route": "/radar"},
                }

        if action_type == "create_strategy_draft":
            name = str(params.get("name") or "AI 趋势策略")
            symbol = str(params.get("symbol") or "BTC/USDT")
            timeframe = str(params.get("timeframe") or "1h")
            sl = float(params.get("stop_loss_pct") or 2.5)
            tp = float(params.get("take_profit_pct") or 6.0)
            style = str(params.get("style") or "trend")
            dsl = _build_default_dsl(symbol, timeframe, sl, tp, style)

            repo = StrategyRepository(db)
            strat = StrategyV2(
                name=name,
                description=f"由 AI Copilot 生成 · {symbol} {timeframe} · 止损 {sl}% / 止盈 {tp}%",
                strategy_type="rule_dsl",
                source_type="ai_copilot",
                status="draft",
                tenant_id=tenant_id,
            )
            repo.create_strategy(strat)
            db.flush()

            ver = StrategyVersion(
                strategy_id=strat.id,
                version_no=1,
                dsl_version="2.5",
                rule_dsl=dsl,
                dsl_hash=compute_dsl_hash(dsl),
                status="draft",
                created_by="ai_copilot",
                tenant_id=tenant_id,
            )
            db.add(ver)
            db.flush()

            dep_info = None
            if params.get("auto_deploy_paper"):
                dep = StrategyDeployment(
                    tenant_id=tenant_id,
                    name=name,
                    strategy_id=str(strat.id),
                    strategy_version_id=str(ver.id),
                    dsl_snapshot=dsl,
                    symbols=[symbol],
                    timeframe=timeframe,
                    broker_provider="paper",
                    execution_mode="paper",
                    status="active",
                    capital_budget=10000.0,
                    risk_per_trade_pct=1.0,
                    max_open_positions=3,
                    stop_loss_pct=sl,
                    take_profit_pct=tp,
                )
                db.add(dep)
                db.flush()
                dep_info = _serialize_deployment_brief(dep)

            _audit(db, tenant_id, actor_user_id, action_type, {"strategy_id": str(strat.id), "name": name, "permission_mode": permission_mode})
            db.commit()
            return {
                "ok": True,
                "card_type": "strategy_created",
                "message": (
                    f"已为你生成策略「{name}」（{symbol} · {timeframe}，止损 -{sl}% / 止盈 +{tp}%）"
                    + ("，并已同步启动 Paper 模拟盘运行。" if dep_info else "，已存入策略工坊，随时可手动微调或一键回测。")
                ),
                "data": {"strategy_id": str(strat.id), "version_id": str(ver.id), "name": name, "dsl": dsl, "deployment": dep_info},
            }

        if action_type == "update_deployment_params":
            dep_id = int(params["deployment_id"])
            dep = db.get(StrategyDeployment, dep_id)
            if dep is None or dep.tenant_id != tenant_id:
                return {"ok": False, "message": f"未找到对应的策略部署 #{dep_id}。"}
            before = _serialize_deployment_brief(dep)
            for field_name in ("stop_loss_pct", "take_profit_pct", "risk_per_trade_pct", "max_open_positions", "timeframe"):
                if field_name in params and params[field_name] is not None:
                    setattr(dep, field_name, params[field_name])
            after = _serialize_deployment_brief(dep)
            _audit(db, tenant_id, actor_user_id, action_type, {"deployment_id": dep.id, "before": before, "after": after, "permission_mode": permission_mode})
            db.commit()
            return {
                "ok": True,
                "card_type": "deployment_updated",
                "message": f"已更新「{dep.name}」参数：止损 {dep.stop_loss_pct:.1f}% · 止盈 {dep.take_profit_pct:.1f}% · 单笔风险 {dep.risk_per_trade_pct:.1f}% · 周期 {dep.timeframe}。",
                "data": {"deployment": after, "before": before},
            }

        if action_type == "toggle_deployment":
            dep_ids = [int(i) for i in (params.get("deployment_ids") or [])]
            target_status = str(params.get("target_status") or "paused")
            updated: list[dict[str, Any]] = []
            blocked_live: list[str] = []
            for did in dep_ids:
                dep = db.get(StrategyDeployment, did)
                if dep is None or dep.tenant_id != tenant_id:
                    continue
                if dep.execution_mode == "live" and target_status == "active" and not settings.live_small_enabled:
                    blocked_live.append(dep.name)
                    continue
                dep.status = target_status
                updated.append(_serialize_deployment_brief(dep))
            _audit(db, tenant_id, actor_user_id, action_type, {"deployment_ids": [u["id"] for u in updated], "target_status": target_status, "permission_mode": permission_mode})
            db.commit()
            verb = "暂停" if target_status == "paused" else ("停止" if target_status == "stopped" else "开启")
            note = f"（实盘策略 {', '.join(blocked_live)} 受系统开关 LIVE_SMALL_ENABLED=false 保护未启用）" if blocked_live else ""
            return {
                "ok": True,
                "card_type": "deployment_toggled",
                "message": f"已{verb} {len(updated)} 个策略部署{note}。",
                "data": {"updated": updated, "blocked_live": blocked_live},
            }

        if action_type == "update_risk_rules":
            # A threshold of 0 or less is not enforceable — the firewall substitutes the
            # DSL default for it — so refuse it instead of storing a limit that is never
            # in force. Above 100 the stored fraction would read back as a percentage,
            # so a saved 150% would be reported and enforced as 1.5%.
            for key, label in (
                ("daily_loss_limit", "单日亏损上限"),
                ("weekly_loss_limit", "每周亏损上限"),
                ("max_drawdown", "最大回撤上限"),
            ):
                raw = params.get(key)
                if raw is None:
                    continue
                try:
                    val = float(raw)
                except (TypeError, ValueError):
                    val = 0.0
                if not (0 < val <= 100.0):
                    return {"ok": False, "message": f"{label}必须在 0–100% 之间，未做修改。"}
            raw_consecutive = params.get("consecutive_losses_limit")
            if raw_consecutive is not None:
                try:
                    consecutive_limit = int(raw_consecutive)
                except (TypeError, ValueError):
                    consecutive_limit = 0
                if consecutive_limit < 1:
                    return {"ok": False, "message": "连亏熔断笔数必须 ≥ 1，未做修改。"}

            q = db.query(RiskPolicyVersion).filter(RiskPolicyVersion.status == "active")
            if tenant_id is None:
                q = q.filter(RiskPolicyVersion.tenant_id.is_(None))
            else:
                q = q.filter(RiskPolicyVersion.tenant_id == tenant_id)
            active_ver = q.order_by(RiskPolicyVersion.created_at.desc()).first()
            if active_ver is None:
                policy = RiskPolicy(name="default_risk_policy", policy_type="global", status="active", tenant_id=tenant_id)
                db.add(policy)
                db.flush()
                pj: dict[str, Any] = {}
                active_ver = RiskPolicyVersion(
                    risk_policy_id=policy.id,
                    version_no=1,
                    status="active",
                    policy_json=pj,
                    policy_hash=hash_string(json.dumps(pj, sort_keys=True)),
                    created_by="ai_copilot",
                    tenant_id=tenant_id,
                )
                db.add(active_ver)
                db.flush()

            before_rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
            pj = dict(active_ver.policy_json or {})
            if params.get("daily_loss_limit") is not None:
                pj["max_daily_loss_pct"] = float(params["daily_loss_limit"]) / 100.0
            if params.get("weekly_loss_limit") is not None:
                pj["max_weekly_loss_pct"] = float(params["weekly_loss_limit"]) / 100.0
            if params.get("max_drawdown") is not None:
                pj["max_drawdown_pct"] = float(params["max_drawdown"]) / 100.0
            if params.get("consecutive_losses_limit") is not None:
                pj["max_consecutive_losses"] = int(params["consecutive_losses_limit"])
            active_ver.policy_json = pj
            active_ver.policy_hash = hash_string(json.dumps(pj, sort_keys=True))
            _audit(db, tenant_id, actor_user_id, action_type, {"before": before_rules.__dict__, "params": params, "permission_mode": permission_mode})
            db.commit()
            after_rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
            return {
                "ok": True,
                "card_type": "risk_rules_updated",
                "message": (
                    f"全局风控红线已更新：单日亏损上限 {after_rules.daily_loss_limit:.1f}% · "
                    f"每周亏损上限 {after_rules.weekly_loss_limit:.1f}% · 最大回撤 {after_rules.max_drawdown:.1f}% · "
                    f"连亏熔断 {after_rules.consecutive_losses_limit} 笔。"
                ),
                "data": {
                    "daily_loss_limit": after_rules.daily_loss_limit,
                    "weekly_loss_limit": after_rules.weekly_loss_limit,
                    "max_drawdown": after_rules.max_drawdown,
                    "consecutive_losses_limit": after_rules.consecutive_losses_limit,
                },
            }

        if action_type == "toggle_block_new_entries":
            want_block = bool(params.get("block", True))
            reason = str(params.get("reason") or "ai_copilot")
            if want_block:
                locks = AccountRiskFirewall.activate_manual_block(
                    reason=reason, db=db, updated_by="ai_copilot", tenant_id=tenant_id,
                )
            else:
                locks = AccountRiskFirewall.deactivate_manual_block(
                    db=db, updated_by="ai_copilot", tenant_id=tenant_id,
                )
            _audit(db, tenant_id, actor_user_id, action_type, {"block": want_block, "reason": reason, "permission_mode": permission_mode})
            db.commit()
            return {
                "ok": True,
                "card_type": "firewall_toggled",
                "message": "已开启账户「禁止开新仓」防火墙保护。" if want_block else "已解除「禁止开新仓」锁定，策略恢复正常入场。",
                "data": {"new_entries_blocked": want_block, "active_locks": locks},
            }

        if action_type == "trigger_emergency_stop":
            deployments = _scoped_deployments(db, tenant_id)
            paused_cnt = 0
            for d in deployments:
                if d.status == "active":
                    d.status = "paused"
                    paused_cnt += 1
            locks = AccountRiskFirewall.activate_manual_block(
                reason=str(params.get("reason") or "copilot_emergency_stop"),
                db=db,
                updated_by="ai_copilot:emergency_stop",
                tenant_id=tenant_id,
            )
            _audit(db, tenant_id, actor_user_id, action_type, {"paused_deployments": paused_cnt, "permission_mode": permission_mode})
            db.commit()
            return {
                "ok": True,
                "card_type": "emergency_stopped",
                "message": f"紧急停止已执行：已立即暂停 {paused_cnt} 个在跑策略并锁定账户禁止开新仓。",
                "data": {"paused_deployments": paused_cnt, "active_locks": locks},
            }

        return {"ok": False, "message": f"不支持的动作类型：{action_type}"}

    def _stage_pending_action(
        self,
        act: PlannedAction,
        permission_mode: PermissionMode,
        tenant_id: int | None,
        actor_user_id: int | None,
    ) -> dict[str, Any]:
        aid = f"act_{uuid.uuid4().hex[:12]}"
        rec = {
            "action_id": aid,
            "tenant_id": tenant_id,
            "actor_user_id": actor_user_id,
            "permission_mode": permission_mode,
            "action_type": act.action_type,
            "title": act.title,
            "tier": act.tier,
            "summary": act.summary,
            "params": act.params,
            "diff": act.diff,
            "manual_route": act.manual_route,
            "invalidates": act.invalidates,
            "created_ts": time.time(),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        with _PENDING_LOCK:
            _prune_expired_locked(rec["created_ts"])
            _PENDING_ACTIONS[aid] = rec
        return self._public_pending(rec)

    async def stage_or_execute_planned(
        self,
        act: PlannedAction,
        permission_mode: PermissionMode,
        db: Session,
        tenant_id: int | None,
        actor_user_id: int | None = None,
    ) -> dict[str, Any]:
        """Shared permission gate used by both Copilot chat and Control Plane MCP tools."""
        if _needs_confirmation(act.tier, permission_mode):
            staged = self._stage_pending_action(act, permission_mode, tenant_id, actor_user_id)
            return {
                "ok": True,
                "status": "pending_confirmation",
                "tier": act.tier,
                "permission_mode": permission_mode,
                "summary": f"已暂存【{act.title}】等待审批（{permission_mode} / {act.tier}）。",
                "pending_action": staged,
            }
        res = await self._execute_action(
            act.action_type, act.params, db, tenant_id, actor_user_id, permission_mode
        )
        return {
            "ok": bool(res.get("ok")),
            "status": "executed" if res.get("ok") else "failed",
            "tier": act.tier,
            "permission_mode": permission_mode,
            "summary": str(res.get("message") or act.title),
            "data": res.get("data"),
            "invalidated_queries": act.invalidates,
        }

    def _resolve_engine(
        self,
        requested: CopilotEngine,
        db: Session | None = None,
        tenant_id: int | None = None,
    ) -> tuple[str, str | None]:
        from app.services.agent_runtime.factory import runtime_status
        from app.services.antigravity_auth_service import check_agy_login_status

        if requested == "native":
            return "native", None

        statuses = runtime_status()
        agy_ok, agy_reason = check_agy_login_status(tenant_id=tenant_id, db=db)
        statuses["antigravity"] = {"available": agy_ok, "reason": agy_reason}

        if requested == "auto":
            for candidate in ("antigravity", "claude-code", "qoder"):
                if statuses.get(candidate, {}).get("available"):
                    return candidate, None
            return "native", None
        info = statuses.get(requested)
        if info and info.get("available"):
            return requested, None
        reason = str(info.get("reason")) if info and info.get("reason") else f"{requested} runtime unavailable"
        return "native", reason

    async def handle_chat(
        self,
        *,
        message: str,
        permission_mode: PermissionMode,
        account_mode: str,
        db: Session,
        tenant_id: int | None,
        actor_user_id: int | None = None,
        engine: CopilotEngine = "auto",
        active_route: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        engine_used, engine_fallback_reason = self._resolve_engine(engine, db=db, tenant_id=tenant_id)
        planned = self._plan_from_message(message, db, tenant_id, account_mode)

        executed: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        tool_chain: list[dict[str, Any]] = []
        invalidates: set[str] = set()
        reply_parts: list[str] = []
        skills_used: list[str] = []
        thinking_steps: list[str] = []

        for act in planned:
            skill_name = _ACTION_TO_SKILL.get(act.action_type)
            if skill_name and skill_name not in skills_used:
                skills_used.append(skill_name)

        thinking_steps.append(
            f"识别指令意图（路由：{active_route or '/'} · 账户：{account_mode} · 权限：{permission_mode}），"
            f"挂载规范：{', '.join(skills_used) if skills_used else 'alphaloop-live-triage'}。"
        )
        if engine_fallback_reason:
            thinking_steps.append(f"所选引擎 {engine} 暂未就绪（{engine_fallback_reason}），已无缝降级至 Built-in Native 引擎执行。")
        else:
            thinking_steps.append(f"使用 {engine_used} 控制平面引擎编排 AlphaLoop MCP 工具链。")

        for act in planned:
            tool_name = _ACTION_TO_MCP_TOOL.get(act.action_type, f"alphaloop_{act.action_type}")
            step_start = time.monotonic()
            if _needs_confirmation(act.tier, permission_mode):
                staged = self._stage_pending_action(act, permission_mode, tenant_id, actor_user_id)
                pending.append(staged)
                step_ms = max(1, int((time.monotonic() - step_start) * 1000))
                tool_chain.append({
                    "tool": tool_name,
                    "tier": act.tier,
                    "status": "pending_approval",
                    "duration_ms": step_ms,
                    "summary": f"已生成 {act.tier} 审批 Diff 卡，等待确认",
                })
                thinking_steps.append(
                    f"工具 mcp.{tool_name}() 风险等级 {act.tier} 命中 {permission_mode} 审批策略，已生成待确认 Diff 卡（{staged['action_id']}）。"
                )
                reply_parts.append(
                    f"已为你准备好【{act.title}】（当前权限：{permission_mode}，需你确认后生效）。请核对下方变更 Diff 并点击确认执行。"
                )
            else:
                res = await self._execute_action(
                    act.action_type, act.params, db, tenant_id, actor_user_id, permission_mode
                )
                step_ms = max(1, int((time.monotonic() - step_start) * 1000))
                ok = bool(res.get("ok"))
                tool_chain.append({
                    "tool": tool_name,
                    "tier": act.tier,
                    "status": "done" if ok else "error",
                    "duration_ms": step_ms,
                    "summary": str(res.get("message") or act.title)[:140],
                })
                thinking_steps.append(
                    f"调用 mcp.{tool_name}()（{act.tier}）{'成功' if ok else '失败'}，耗时 {step_ms}ms。"
                )
                executed.append({
                    "action_type": act.action_type,
                    "title": act.title,
                    "tier": act.tier,
                    "manual_route": act.manual_route,
                    "diff": act.diff,
                    "result": res,
                })
                invalidates.update(act.invalidates)
                if res.get("message"):
                    reply_parts.append(str(res["message"]))

        total_ms = max(1, int((time.monotonic() - t0) * 1000))
        thinking_summary = (
            f"挂载 {len(skills_used)} 项 Ops Skill · 编排 {len(tool_chain)} 次 MCP 工具调用 · 耗时 {total_ms}ms"
        )

        return {
            "reply": "\n".join(reply_parts) or "已处理你的指令。",
            "permission_mode": permission_mode,
            "engine_requested": engine,
            "engine_used": engine_used,
            "engine_fallback_reason": engine_fallback_reason,
            "skills_used": skills_used,
            "thinking": {
                "summary": thinking_summary,
                "steps": thinking_steps,
                "duration_ms": total_ms,
                "skills_loaded": skills_used,
            },
            "tool_chain": tool_chain,
            "actions_executed": executed,
            "pending_actions": pending,
            "invalidated_queries": sorted(invalidates),
        }

    async def confirm_action(
        self,
        *,
        action_id: str,
        db: Session,
        tenant_id: int | None,
        actor_user_id: int | None = None,
    ) -> dict[str, Any] | None:
        with _PENDING_LOCK:
            _prune_expired_locked(time.time())
            rec = _PENDING_ACTIONS.get(action_id)
            if rec is None or rec.get("tenant_id") != tenant_id:
                return None
            _PENDING_ACTIONS.pop(action_id, None)

        res = await self._execute_action(
            rec["action_type"],
            rec["params"],
            db,
            tenant_id,
            actor_user_id or rec.get("actor_user_id"),
            rec.get("permission_mode", "balanced"),
        )
        return {
            "action_id": action_id,
            "status": "executed" if res.get("ok") else "failed",
            "title": rec["title"],
            "action_type": rec["action_type"],
            "manual_route": rec["manual_route"],
            "result": res,
            "invalidated_queries": rec.get("invalidates", []),
        }

    def reject_action(self, *, action_id: str, tenant_id: int | None) -> bool:
        with _PENDING_LOCK:
            rec = _PENDING_ACTIONS.get(action_id)
            if rec is None or rec.get("tenant_id") != tenant_id:
                return False
            _PENDING_ACTIONS.pop(action_id, None)
            return True
