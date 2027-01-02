"""Risk BFF Aggregator"""
from __future__ import annotations

import logging

from app.config import settings
from app.services.runtime_redis_store import RuntimeRedisStore
from app.services.account_risk_firewall import (
    AccountRiskFirewall,
    REASON_CONSECUTIVE_UNAVAILABLE,
    REASON_DAILY_PNL_UNAVAILABLE,
    REASON_EQUITY_UNAVAILABLE,
    REASON_MANUAL_BLOCK,
    REASON_STATE_STALE,
    REASON_UNVERIFIED,
    REASON_WEEKLY_PNL_UNAVAILABLE,
    policy_from_rules,
)
from app.services.stop_protection_service import StopProtectionService
from app.services.volatility_lock_service import VolatilityLockService
from app.domain.dsl import AccountRiskPolicy

logger = logging.getLogger(__name__)

# A guard flips to "warning" once this share of its limit has been consumed.
_WARNING_RATIO = 0.8


def _guard(key: str, label: str, consumed: float, limit: float) -> dict:
    """Build one guard row from the *consumed* budget, never from |PnL|.

    ``current_value`` is the amount of the limit already used up, so a profitable
    day reports 0 consumed and a full remaining budget instead of filling the gauge.
    """
    consumed = max(0.0, float(consumed))
    limit = float(limit)
    if limit > 0:
        remaining = max(0.0, 1.0 - consumed / limit)
        status = "warning" if consumed >= limit * _WARNING_RATIO else "healthy"
    else:
        # Unusable limit → fail closed rather than reporting a healthy full budget.
        remaining = 0.0
        status = "warning"
    return {
        "key": key,
        "label": label,
        "current_value": round(consumed, 6),
        "limit_value": limit,
        "remaining_pct": round(remaining, 6),
        "status": status,
        "reason_codes": [],
    }


def _unavailable_guard(key: str, label: str, limit: float, reason_code: str) -> dict:
    """Guard that cannot be evaluated — never rendered as a healthy full budget."""
    return {
        "key": key,
        "label": label,
        "current_value": None,
        "limit_value": float(limit),
        "remaining_pct": None,
        "status": "unavailable",
        "reason_codes": [reason_code],
    }


def _loss_guard(
    key: str,
    label: str,
    pnl: float | None,
    equity: float | None,
    limit: float,
    pnl_reason: str,
) -> dict:
    """Loss guard in fraction-of-equity units (same unit as the policy limit)."""
    if pnl is None:
        return _unavailable_guard(key, label, limit, pnl_reason)
    if equity is None or equity <= 0:
        return _unavailable_guard(key, label, limit, REASON_EQUITY_UNAVAILABLE)
    return _guard(key, label, max(0.0, -float(pnl)) / float(equity), limit)


class RiskAggregator:
    def __init__(self):
        self._store = RuntimeRedisStore(redis_url=settings.redis_url)
        self._stop_svc = StopProtectionService(redis_store=self._store)
        self._vol_svc = VolatilityLockService(redis_store=self._store)

    @staticmethod
    def _policy_from_rules(rules) -> AccountRiskPolicy:
        """Build the *enforced* policy from the tenant's effective risk rules.

        Delegates to the firewall's own builder so the limits this page displays are the
        limits ``check()`` enforces.
        """
        return policy_from_rules(rules)

    async def overview(
        self,
        account_id: str = "default",
        db=None,
        tenant_id: int | None = None,
    ) -> dict:
        from app.services.risk_rules_service import RiskRulesService

        rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
        policy = self._policy_from_rules(rules)
        # Shared process-wide store: the enforcement path (engines, trade sync)
        # and this display path must read the same realized account state.
        firewall = AccountRiskFirewall(policy=policy)
        risk_state = await firewall.check(account_id, tenant_id=tenant_id)
        emergency_locked = await firewall.emergency_locked(account_id, tenant_id=tenant_id)

        # Loss consumed, not |PnL|, and in the same unit as the limit: a fraction
        # of account equity.  Unknown inputs render as "unavailable", never as a
        # healthy full budget.
        stale = risk_state.reason_code == REASON_STATE_STALE
        unverified = risk_state.reason_code == REASON_UNVERIFIED
        if stale or unverified:
            # Every guard is unverifiable for one shared reason — not for three different
            # ones. `unverified` means nothing ever published this account's realized state,
            # which is not the same as a publisher that exists and went stale.
            shared_reason = REASON_STATE_STALE if stale else REASON_UNVERIFIED
            guards = [
                _unavailable_guard(key, label, limit, shared_reason)
                for key, label, limit in (
                    ("daily_loss", "日亏损限制", policy.max_daily_loss),
                    ("weekly_loss", "周亏损限制", policy.max_weekly_loss),
                    ("consecutive_loss", "连续亏损", float(policy.max_consecutive_losses)),
                )
            ]
        else:
            guards = [
                _loss_guard(
                    "daily_loss", "日亏损限制",
                    risk_state.daily_pnl, risk_state.equity,
                    policy.max_daily_loss, REASON_DAILY_PNL_UNAVAILABLE,
                ),
                _loss_guard(
                    "weekly_loss", "周亏损限制",
                    risk_state.weekly_pnl, risk_state.equity,
                    policy.max_weekly_loss, REASON_WEEKLY_PNL_UNAVAILABLE,
                ),
                (
                    _guard(
                        "consecutive_loss", "连续亏损",
                        float(risk_state.consecutive_losses), float(policy.max_consecutive_losses),
                    )
                    if risk_state.consecutive_losses is not None
                    else _unavailable_guard(
                        "consecutive_loss", "连续亏损",
                        float(policy.max_consecutive_losses), REASON_CONSECUTIVE_UNAVAILABLE,
                    )
                ),
            ]

        # POST /api/risk/unblock only clears the manual block. A guard that refused entries
        # because its inputs are unverifiable (or a limit is reached) stays refused, and so does
        # the recorded kill switch — advertising "unblock" there would promise a state the
        # endpoint cannot deliver.
        unblockable = risk_state.reason_code == REASON_MANUAL_BLOCK

        # D26: an allowed account whose guards could not be evaluated enforces none of them,
        # so "normal" would advertise a defence line nobody measured. The fail-open decision
        # itself is unchanged — `account_state` and `available_actions` still report what
        # `check()` decided.
        unmeasurable_codes: list[str] = []
        for guard in guards:
            if guard["status"] != "unavailable":
                continue
            for code in guard["reason_codes"]:
                if code not in unmeasurable_codes:
                    unmeasurable_codes.append(code)

        if not risk_state.allowed:
            state = risk_state.decision
            reason_codes = [risk_state.reason_code]
        elif unmeasurable_codes:
            state = "unknown"
            reason_codes = unmeasurable_codes
        else:
            state = "normal"
            reason_codes = []

        return {
            "state": state,
            "reason_codes": reason_codes,
            "available_actions": [
                {"type": "emergency_stop", "enabled": True, "label": "紧急停止", "confirm_required": True},
                {"type": "block_new_entries", "enabled": risk_state.allowed, "label": "禁止新开仓"},
                {"type": "unblock", "enabled": unblockable, "label": "解除禁止"},
            ],
            "account_state": risk_state.decision,
            # Seconds since the realized snapshot was measured; None when nothing is recorded.
            "state_age_s": risk_state.state_age_s,
            # Manual block (POST /api/v2/emergency/stop) locks entries too — it must
            # not be reported as "not locked".
            "emergency_locked": emergency_locked,
            "guards": guards,
            "active_locks": AccountRiskFirewall.current_locks(tenant_id=tenant_id),
        }
