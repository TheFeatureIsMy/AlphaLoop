"""Workflow BFF Aggregator — Daily Trading Loop §4"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone

from app.config import settings
from app.domain.enums import WorkflowStepName, WorkflowStepStatus, WorkflowGlobalState
from app.services.runtime_redis_store import RuntimeRedisStore
from app.services.account_risk_firewall import AccountRiskFirewall, REASON_UNVERIFIED
from app.services.freqtrade_client import FreqtradeClient

logger = logging.getLogger(__name__)

# Display labels for machine reason codes; an unmapped code is shown verbatim, never guessed.
_REASON_LABELS = {
    "redis_unavailable": "Redis 不可用",
    "freqtrade_unavailable": "Freqtrade 未连接",
    "account_equity_unavailable": "账户权益未同步",
    "daily_pnl_unavailable": "当日盈亏未同步",
    "weekly_pnl_unavailable": "本周盈亏未同步",
    "consecutive_losses_unavailable": "连亏次数未同步",
    "risk_state_stale": "风控读数已过期",
    "daily_loss_limit_reached": "已达日亏上限",
    "weekly_loss_limit_reached": "已达周亏上限",
    "consecutive_loss_limit_reached": "已达连亏上限",
    "manual_block_active": "已手动禁止开新仓",
    "kill_switch_active": "熔断开关已触发",
}


def _reason_label(code: str) -> str:
    return _REASON_LABELS.get(str(code), str(code))

STEP_DEFINITIONS = [
    {
        "step": WorkflowStepName.MISSION_CONTROL,
        "title": "今日状态",
        "question": "今天能不能交易？",
        "jump_target": "liveReadiness",
    },
    {
        "step": WorkflowStepName.OPPORTUNITY,
        "title": "信号机会",
        "question": "有哪些机会？",
        "jump_target": "signalCenter",
    },
    {
        "step": WorkflowStepName.STRATEGY,
        "title": "策略草稿",
        "question": "机会能不能变成策略？",
        "jump_target": "strategyWorkspace",
    },
    {
        "step": WorkflowStepName.MTF_DEFENSE,
        "title": "MTF防御",
        "question": "多周期结构是否安全？",
        "jump_target": "structureMatrix",
    },
    {
        "step": WorkflowStepName.VALIDATION,
        "title": "回测验证",
        "question": "历史和模拟是否有效？",
        "jump_target": "backtestSimulation",
    },
    {
        "step": WorkflowStepName.RISK_GATE,
        "title": "风控准入",
        "question": "能不能实盘？",
        "jump_target": "riskCenter",
    },
    {
        "step": WorkflowStepName.EXECUTION,
        "title": "执行监控",
        "question": "执行是否正常？",
        "jump_target": "executionCenter",
    },
    {
        "step": WorkflowStepName.REVIEW,
        "title": "交易复盘",
        "question": "为什么赚亏？",
        "jump_target": "growthReview",
    },
    {
        "step": WorkflowStepName.EVOLUTION,
        "title": "策略进化",
        "question": "是否生成影子策略并升级？",
        "jump_target": "strategyOptimization",
    },
]


class WorkflowAggregator:
    def __init__(self):
        self._store = RuntimeRedisStore(redis_url=settings.redis_url)
        self._ft = FreqtradeClient(base_url=settings.freqtrade_url)
        # No explicit policy: `check()` resolves the tenant's configured rules, so this
        # summary reports the limits the engines actually enforce.
        self._firewall = AccountRiskFirewall(redis_store=self._store)

    async def get_daily_workflow(
        self,
        target_date: date | None = None,
        tenant_id: int | None = None,
        force: bool = False,
    ) -> dict:
        if target_date is None:
            target_date = date.today()

        # The cached payload carries this tenant's firewall state, so the key must carry it too.
        cache_key = f"alphaloop:workflow:daily:{target_date.isoformat()}:tenant:{tenant_id}"
        # An explicit refresh must re-evaluate: serving the cached payload would make the
        # "重新检查" action answer with the state the user is trying to re-check.
        cached = None if force else await self._store._get(cache_key)
        if cached:
            return cached

        steps = []
        for defn in STEP_DEFINITIONS:
            step_data = await self._evaluate_step(defn, tenant_id)
            steps.append(step_data)

        current_step = self._determine_current_step(steps)
        global_state = self._determine_global_state(steps)

        result = {
            "workflow_id": f"daily_{target_date.isoformat()}",
            "date": target_date.isoformat(),
            "global_state": global_state,
            "current_step": current_step,
            "steps": steps,
        }

        await self._store._set(cache_key, result, ttl=30)
        return result

    async def _evaluate_step(self, defn: dict, tenant_id: int | None) -> dict:
        step_name = defn["step"]
        try:
            if step_name == WorkflowStepName.MISSION_CONTROL:
                return await self._eval_mission_control(defn, tenant_id)
            elif step_name == WorkflowStepName.OPPORTUNITY:
                return await self._eval_opportunity(defn)
            elif step_name == WorkflowStepName.STRATEGY:
                return await self._eval_strategy(defn)
            elif step_name == WorkflowStepName.RISK_GATE:
                return await self._eval_risk_gate(defn, tenant_id)
            elif step_name == WorkflowStepName.EXECUTION:
                return await self._eval_execution(defn)
            else:
                return self._default_step(defn, WorkflowStepStatus.NOT_STARTED)
        except Exception as e:
            logger.warning("workflow step %s evaluation failed: %s", step_name.value, e)
            return self._default_step(defn, WorkflowStepStatus.NOT_STARTED, "评估失败，数据暂不可用")

    async def _eval_mission_control(self, defn: dict, tenant_id: int | None) -> dict:
        risk_state = await self._firewall.check("default", tenant_id=tenant_id)
        redis_ok = await self._store.ping()
        ft_state = "unknown"
        try:
            version = await self._ft.version()
            ft_state = "healthy" if version else "unavailable"
        except Exception:
            ft_state = "unavailable"

        blocking = []
        if not redis_ok:
            blocking.append("redis_unavailable")
        if ft_state != "healthy":
            blocking.append("freqtrade_unavailable")
        if not risk_state.allowed:
            blocking.append(risk_state.reason_code)

        # An allowed-but-unverified firewall means no publisher ever recorded realized PnL,
        # so no loss budget was evaluated. Calling that "healthy" claims protection that
        # does not exist.
        risk_verified = risk_state.reason_code != REASON_UNVERIFIED

        if blocking:
            status = WorkflowStepStatus.BLOCKED
            summary = f"系统异常：{'、'.join(_reason_label(b) for b in blocking)}"
        elif not risk_verified:
            status = WorkflowStepStatus.ATTENTION
            summary = "系统可用，但亏损预算未校验：该账户从未上报已实现盈亏，开仓不受亏损上限保护"
        else:
            status = WorkflowStepStatus.PASSED
            summary = "系统健康，允许 paper / dry-run"

        return {
            "step": defn["step"].value,
            "status": status.value,
            "title": defn["title"],
            "question": defn["question"],
            "summary": summary,
            "count": None,
            "blocking_reasons": blocking,
            "risk_verified": risk_verified,
            "available_actions": [
                {"type": "open_live_readiness", "enabled": True, "label": "查看详情"},
                {"type": "run_system_check", "enabled": True, "label": "重新检查"},
            ],
            "jump_target": defn["jump_target"],
        }

    async def _eval_opportunity(self, defn: dict) -> dict:
        cached = await self._store._get("alphaloop:workflow:signal_count")
        raw_count = cached.get("count") if isinstance(cached, dict) else None
        # An absent counter is "not measured", never "zero signals".
        active_count = raw_count if isinstance(raw_count, int) and not isinstance(raw_count, bool) else None

        if active_count is None:
            status = WorkflowStepStatus.NOT_STARTED
            summary = "信号数未接入统计"
        elif active_count > 0:
            status = WorkflowStepStatus.ATTENTION
            summary = f"发现 {active_count} 个 active signals"
        else:
            status = WorkflowStepStatus.READY
            summary = "暂无新信号"

        return {
            "step": defn["step"].value,
            "status": status.value,
            "title": defn["title"],
            "question": defn["question"],
            "summary": summary,
            "count": active_count,
            "blocking_reasons": [],
            "available_actions": [
                {"type": "open_signal_center", "enabled": True, "label": "查看信号"},
                {"type": "run_ai_research", "enabled": True, "label": "AI 投研"},
            ],
            "jump_target": defn["jump_target"],
        }

    async def _eval_strategy(self, defn: dict) -> dict:
        return {
            "step": defn["step"].value,
            "status": WorkflowStepStatus.READY.value,
            "title": defn["title"],
            "question": defn["question"],
            "summary": "策略管理就绪",
            "count": None,
            "blocking_reasons": [],
            "available_actions": [
                {"type": "open_strategy_workspace", "enabled": True, "label": "策略工作台"},
                {"type": "create_strategy_draft", "enabled": True, "label": "新建策略"},
            ],
            "jump_target": defn["jump_target"],
        }

    async def _eval_risk_gate(self, defn: dict, tenant_id: int | None) -> dict:
        risk_state = await self._firewall.check("default", tenant_id=tenant_id)
        blocking = []
        if not risk_state.allowed:
            blocking.append(risk_state.reason_code)

        # "Allowed" and "verified" are different answers: an account that never reported
        # realized PnL passes the gate with every loss guard unmeasured.
        risk_verified = risk_state.reason_code != REASON_UNVERIFIED

        if blocking:
            status = WorkflowStepStatus.BLOCKED
            summary = f"风控拦截：{_reason_label(risk_state.reason_code)}"
        elif not risk_verified:
            status = WorkflowStepStatus.ATTENTION
            summary = "亏损预算未校验：该账户从未上报已实现盈亏，开仓未被亏损上限保护"
        else:
            status = WorkflowStepStatus.PASSED
            summary = "风控允许交易"

        return {
            "step": defn["step"].value,
            "status": status.value,
            "title": defn["title"],
            "question": defn["question"],
            "summary": summary,
            "count": None,
            "blocking_reasons": blocking,
            "risk_verified": risk_verified,
            "available_actions": [
                {"type": "open_risk_center", "enabled": True, "label": "风控中心"},
            ],
            "jump_target": defn["jump_target"],
        }

    async def _eval_execution(self, defn: dict) -> dict:
        ft_state = "unknown"
        try:
            version = await self._ft.version()
            ft_state = "healthy" if version else "unavailable"
        except Exception:
            ft_state = "unavailable"

        if ft_state == "healthy":
            status = WorkflowStepStatus.RUNNING
            summary = "Freqtrade 运行中"
        else:
            status = WorkflowStepStatus.NOT_STARTED
            summary = "Freqtrade 未连接"

        return {
            "step": defn["step"].value,
            "status": status.value,
            "title": defn["title"],
            "question": defn["question"],
            "summary": summary,
            "count": None,
            "blocking_reasons": [] if ft_state == "healthy" else ["freqtrade_unavailable"],
            "available_actions": [
                {"type": "open_execution_center", "enabled": True, "label": "执行中心"},
            ],
            "jump_target": defn["jump_target"],
        }

    def _default_step(self, defn: dict, status: WorkflowStepStatus, summary: str | None = None) -> dict:
        return {
            "step": defn["step"].value,
            "status": status.value,
            "title": defn["title"],
            "question": defn["question"],
            "summary": summary if summary is not None else f"{defn['title']}暂未接入自动评估",
            "count": None,
            "blocking_reasons": [],
            "available_actions": [
                {"type": f"open_{defn['jump_target']}", "enabled": True, "label": "查看"},
            ],
            "jump_target": defn["jump_target"],
        }

    def _determine_current_step(self, steps: list[dict]) -> str:
        for step in steps:
            if step["status"] in (
                WorkflowStepStatus.BLOCKED.value,
                WorkflowStepStatus.ATTENTION.value,
                WorkflowStepStatus.NOT_STARTED.value,
            ):
                return step["step"]
        return steps[-1]["step"]

    def _determine_global_state(self, steps: list[dict]) -> str:
        statuses = [s["status"] for s in steps]
        if WorkflowStepStatus.BLOCKED.value in statuses:
            return WorkflowGlobalState.BLOCKED.value
        if WorkflowStepStatus.ATTENTION.value in statuses:
            return WorkflowGlobalState.ATTENTION.value
        if all(s in (WorkflowStepStatus.PASSED.value, WorkflowStepStatus.RUNNING.value) for s in statuses):
            return WorkflowGlobalState.COMPLETED.value
        return WorkflowGlobalState.READY.value
