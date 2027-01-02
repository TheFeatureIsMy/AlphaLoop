from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import Any, Optional

from app.domain.dsl import AccountRiskPolicy
from app.services.runtime_redis_store import RuntimeRedisStore

logger = logging.getLogger(__name__)

# Module-level manual block state (global + per-tenant), mirrored from
# system_settings on startup and on every write so a restart cannot silently
# re-enable new entries and tenants remain isolated.
_manual_block_active: bool = False
_manual_block_reason: str | None = None
_tenant_manual_blocks: dict[int, tuple[bool, str | None]] = {}

MANUAL_BLOCK_KEY = "risk.manual_block"
MANUAL_BLOCK_CATEGORY = "risk"

# Reason codes for guards that cannot be evaluated.  The loss limits are
# fractions of account equity, so a missing equity (or a missing realized PnL)
# makes the guard unverifiable — the firewall fails closed instead of silently
# allowing entries against a budget nobody can measure.
REASON_EQUITY_UNAVAILABLE = "account_equity_unavailable"
REASON_DAILY_PNL_UNAVAILABLE = "daily_pnl_unavailable"
REASON_WEEKLY_PNL_UNAVAILABLE = "weekly_pnl_unavailable"
REASON_CONSECUTIVE_UNAVAILABLE = "consecutive_losses_unavailable"
# The snapshot exists but cannot be proven to describe the current session.
REASON_STATE_STALE = "risk_state_stale"
# The tenant's configured limits could not be read, so the limit to enforce is unknown.
REASON_POLICY_UNAVAILABLE = "risk_policy_unavailable"
# Nothing has ever published this account's realized state. Broker accounts have no
# realized-PnL record in the platform at all (only the freqtrade sync loop publishes
# one), so refusing every order there would make them unusable while claiming a
# protection that never existed. Entries are allowed and the loss guards are reported
# as unmeasurable, so no surface advertises a limit nothing enforces.
REASON_UNVERIFIED = "account_risk_unverified"

# A published snapshot only evidences the account's realized state while it is recent. The
# publisher refreshes every ``trade_sync_interval_s`` (15s by default); past this age the
# recorded daily PnL may belong to a previous day, so it is treated as unrecorded instead of
# being enforced as today's budget.
MAX_STATE_AGE_S = 600.0

# Locks that mean "entries are blocked by an operator / emergency action".
REASON_MANUAL_BLOCK = "manual_block_active"
REASON_KILL_SWITCH = "kill_switch_active"
EMERGENCY_REASON_CODES = (REASON_KILL_SWITCH, REASON_MANUAL_BLOCK)

_shared_store: RuntimeRedisStore | None = None


def _get_shared_store() -> RuntimeRedisStore:
    """Process-wide runtime store used when a caller does not supply one.

    Without a shared store every ``AccountRiskFirewall()`` instance kept its own
    empty in-memory state, so the loss guard could never observe a recorded
    trade result (the guard was dead).  Callers that need isolation (aggregators,
    tests) still pass their own store.
    """
    global _shared_store
    if _shared_store is None:
        from app.config import settings

        _shared_store = RuntimeRedisStore(redis_url=settings.redis_url)
    return _shared_store


def _finite_number(value: Any) -> float | None:
    """Return *value* as a finite float, or None when it is not a real number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def _loss_fraction(pnl: float | None, equity: float | None) -> float | None:
    """Realized loss expressed as a fraction of account equity (None if undefined)."""
    if pnl is None or equity is None or equity <= 0:
        return None
    return max(0.0, -float(pnl)) / float(equity)


def _state_age(state: dict) -> float | None:
    """Seconds since *state* was measured, or None when it carries no timestamp."""
    as_of = _finite_number(state.get("as_of"))
    if as_of is None:
        return None
    return max(0.0, time.time() - as_of)


def policy_from_rules(rules: Any) -> AccountRiskPolicy:
    """Build the enforceable policy from a tenant's effective risk rules.

    ``GET /api/risk/rules`` reports ``RiskRulesService`` thresholds in percent, so every
    surface that enforces or displays a limit must be driven by this one source —
    otherwise a tenant that configured 5% daily is displayed 5% but blocked at the DSL
    default 3%.
    """
    defaults = AccountRiskPolicy()

    def _fraction(pct: Any, default: float) -> float:
        try:
            val = float(pct) / 100.0
        except (TypeError, ValueError):
            return default
        return val if math.isfinite(val) and val > 0 else default

    daily = _fraction(getattr(rules, "daily_loss_limit", None), defaults.max_daily_loss)
    weekly = _fraction(getattr(rules, "weekly_loss_limit", None), defaults.max_weekly_loss)
    try:
        consecutive = int(getattr(rules, "consecutive_losses_limit", None))
    except (TypeError, ValueError):
        consecutive = defaults.max_consecutive_losses
    if consecutive < 1:
        consecutive = 1

    try:
        return AccountRiskPolicy(
            max_daily_loss=daily,
            max_weekly_loss=weekly,
            max_consecutive_losses=consecutive,
        )
    except Exception:
        # Honour the configured thresholds even when they fall outside the DSL policy
        # bounds so displayed == enforced; never silently clamp.
        logger.warning(
            "risk rules outside AccountRiskPolicy bounds; enforcing configured values "
            "(daily=%s weekly=%s consecutive=%s)", daily, weekly, consecutive,
        )
        return AccountRiskPolicy.model_construct(
            max_daily_loss=daily,
            max_weekly_loss=weekly,
            max_consecutive_losses=consecutive,
            kill_switch_enabled=True,
        )


def resolve_tenant_policy(tenant_id: int) -> AccountRiskPolicy | None:
    """The policy *tenant_id*'s configured rules amount to, or None when unreadable.

    Falling back to the DSL default here would silently enforce a limit the tenant never
    configured while every surface displayed the configured one.
    """
    from sqlalchemy import text

    from app.database import SessionLocal
    from app.services.risk_rules_service import RiskRulesService

    session = SessionLocal()
    try:
        if session.get_bind().dialect.name == "postgresql":
            session.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(tenant_id)},
            )
        return policy_from_rules(RiskRulesService().get_effective(session, tenant_id=tenant_id))
    except Exception:
        logger.warning("risk rules unreadable for tenant=%s", tenant_id, exc_info=True)
        return None
    finally:
        session.close()


@dataclass
class AccountRiskState:
    allowed: bool
    decision: str
    reason_code: str
    # None means "never recorded / unknown" — unknown is never reported as 0.0.
    daily_pnl: float | None = None
    weekly_pnl: float | None = None
    consecutive_losses: int | None = None
    # Account equity the loss fractions are measured against (None when unknown).
    equity: float | None = None
    # Seconds since the realized snapshot was measured (None when undated or unrecorded).
    state_age_s: float | None = None


class AccountRiskFirewall:
    MANUAL_BLOCK_KEY = MANUAL_BLOCK_KEY
    MANUAL_BLOCK_CATEGORY = MANUAL_BLOCK_CATEGORY

    def __init__(self, policy: Optional[AccountRiskPolicy] = None, redis_store: Optional[RuntimeRedisStore] = None):
        self._policy = policy or AccountRiskPolicy()
        # An explicit policy is the caller's own contract (aggregators, tests). Without one,
        # `check()` resolves the tenant's configured rules so enforcement matches what the
        # risk surfaces display.
        self._policy_explicit = policy is not None
        # Default to the process-wide store: an instance-local dict meant every
        # `AccountRiskFirewall()` caller observed an empty state, so recorded
        # trade results could never reach the guard.
        self._store = redis_store if redis_store is not None else _get_shared_store()
        self._states: dict[str, dict] = {}

    @classmethod
    def reset_shared_store(cls) -> None:
        """Drop the process-wide default store (test isolation helper)."""
        global _shared_store
        _shared_store = None

    @property
    def policy(self) -> AccountRiskPolicy:
        """The policy actually enforced by this firewall (loss limits are fractions)."""
        return self._policy

    @classmethod
    def key_for_tenant(cls, tenant_id: int | None = None) -> str:
        if tenant_id is None:
            return cls.MANUAL_BLOCK_KEY
        return f"{cls.MANUAL_BLOCK_KEY}.tenant.{tenant_id}"

    @classmethod
    def activate_manual_block(
        cls,
        reason: str = "manual",
        db=None,
        updated_by: str = "api",
        tenant_id: int | None = None,
    ) -> list[dict]:
        """Activate a manual block lock and persist it when a session is given."""
        global _manual_block_active, _manual_block_reason
        if tenant_id is None:
            _manual_block_active = True
            _manual_block_reason = reason
        else:
            _tenant_manual_blocks[tenant_id] = (True, reason)
        if db is not None:
            cls._persist(
                db, active=True, reason=reason, updated_by=updated_by,
                key=cls.key_for_tenant(tenant_id),
            )
        return cls.current_locks(tenant_id=tenant_id)

    @classmethod
    def deactivate_manual_block(
        cls,
        db=None,
        updated_by: str = "api",
        tenant_id: int | None = None,
    ) -> list[dict]:
        """Deactivate the manual block lock and persist the cleared state."""
        global _manual_block_active, _manual_block_reason
        if tenant_id is None:
            _manual_block_active = False
            _manual_block_reason = None
            _tenant_manual_blocks.clear()
        else:
            _tenant_manual_blocks.pop(tenant_id, None)
        if db is not None:
            cls._persist(
                db, active=False, reason=None, updated_by=updated_by,
                key=cls.key_for_tenant(tenant_id),
            )
        return cls.current_locks(tenant_id=tenant_id)

    @classmethod
    def current_locks(cls, tenant_id: int | None = None) -> list[dict]:
        locks: list[dict] = []
        if _manual_block_active:
            locks.append({"lock": "manual_block", "reason": _manual_block_reason or "manual"})
        if tenant_id is not None:
            t_active, t_reason = _tenant_manual_blocks.get(tenant_id, (False, None))
            if t_active:
                locks.append({"lock": "manual_block", "reason": t_reason or "manual", "tenant_id": tenant_id})
        return locks

    # Backward-compatible alias for existing callers/tests.
    @classmethod
    def _current_locks(cls) -> list[dict]:
        return cls.current_locks()

    @classmethod
    def _persist(
        cls, db, *, active: bool, reason: str | None, updated_by: str,
        key: str = MANUAL_BLOCK_KEY,
    ) -> None:
        from app.services.system_settings import SystemSettingsService

        SystemSettingsService().upsert(
            db,
            key,
            {"active": active, "reason": reason},
            MANUAL_BLOCK_CATEGORY,
            updated_by=updated_by,
        )
        db.commit()

    @classmethod
    def load_persisted_block(cls, db=None) -> list[dict]:
        """Sync in-memory state from system_settings (called at startup)."""
        from app.database import SessionLocal
        from app.models.system_settings import SystemSetting
        from app.services.system_settings import SystemSettingsService

        global _manual_block_active, _manual_block_reason
        own_session = db is None
        session = db or SessionLocal()
        try:
            row = SystemSettingsService().get(session, MANUAL_BLOCK_KEY)
            value = (row.value or {}) if row is not None else {}
            _manual_block_active = bool(value.get("active"))
            _manual_block_reason = value.get("reason") if _manual_block_active else None

            _tenant_manual_blocks.clear()
            prefix = f"{MANUAL_BLOCK_KEY}.tenant."
            tenant_rows = (
                session.query(SystemSetting)
                .filter(SystemSetting.key.like(f"{prefix}%"))
                .all()
            )
            for trow in tenant_rows:
                suffix = trow.key[len(prefix):]
                try:
                    tid = int(suffix)
                except ValueError:
                    continue
                tval = trow.value or {}
                if tval.get("active"):
                    _tenant_manual_blocks[tid] = (True, tval.get("reason"))
        except Exception:
            logger.exception("failed to load persisted manual block; keeping memory state")
        finally:
            if own_session:
                session.close()
        return cls.current_locks()

    @staticmethod
    def _state_key(account_id: str, tenant_id: int | None = None) -> str:
        """Tenant-scoped state key.

        Callers pass the literal ``"default"`` account id for every tenant, so a
        tenant-less key would mix two tenants' realized PnL in one bucket.
        """
        return f"tenant:{tenant_id}" if tenant_id is not None else account_id

    async def _load_state(self, account_id: str, tenant_id: int | None = None) -> dict | None:
        """Return the recorded runtime state, or None when nothing was ever recorded."""
        key = self._state_key(account_id, tenant_id)
        if self._store:
            cached = await self._store.read_account_risk_state(key)
            if cached:
                return cached
        return self._states.get(key)

    async def _save_state(self, account_id: str, state: dict, tenant_id: int | None = None) -> None:
        key = self._state_key(account_id, tenant_id)
        self._states[key] = state
        if self._store:
            await self._store.write_account_risk_state(key, state, ttl=86400)

    async def emergency_locked(self, account_id: str, tenant_id: int | None = None) -> bool:
        """True when an entry-blocking emergency lock is active.

        Covers both the persistent manual block (engaged by
        ``POST /api/v2/emergency/stop``) and the account kill switch.  This is
        independent of whether the loss budget can be evaluated.
        """
        if self.current_locks(tenant_id=tenant_id):
            return True
        state = await self._load_state(account_id, tenant_id=tenant_id)
        return bool(isinstance(state, dict) and state.get("kill_switch"))

    async def check(
        self,
        account_id: str,
        tenant_id: int | None = None,
        equity: float | None = None,
    ) -> AccountRiskState:
        raw = await self._load_state(account_id, tenant_id=tenant_id)
        state: dict = raw if isinstance(raw, dict) else {}

        # A record that carries no realized figures at all is an operator lock, not a
        # measurement: toggling the kill switch writes one, and it must not be mistaken for
        # a snapshot whose publisher went blind.
        carries_realized = any(
            key in state for key in ("daily_pnl", "weekly_pnl", "consecutive_losses")
        )

        # A snapshot that cannot be proven recent is not evidence of the current session's
        # realized state, so its numbers are dropped rather than enforced. An undated record
        # is treated the same way: undated is unverifiable, not fresh.
        state_age_s = _state_age(state) if raw is not None else None
        stale = carries_realized and (state_age_s is None or state_age_s > MAX_STATE_AGE_S)
        measured = carries_realized and not stale

        # Unknown stays unknown: a missing record is never reported as 0.0.
        daily_pnl = _finite_number(state.get("daily_pnl")) if measured else None
        weekly_pnl = _finite_number(state.get("weekly_pnl")) if measured else None
        raw_consecutive = state.get("consecutive_losses") if measured else None
        consecutive = (
            int(raw_consecutive)
            if isinstance(raw_consecutive, int) and not isinstance(raw_consecutive, bool)
            else None
        )
        recorded_equity = _finite_number(state.get("equity")) if measured else None
        effective_equity = _finite_number(equity)
        if effective_equity is None:
            effective_equity = recorded_equity

        def _decision(allowed: bool, reason_code: str) -> AccountRiskState:
            return AccountRiskState(
                allowed=allowed,
                decision="allow" if allowed else "reject_order",
                reason_code=reason_code,
                daily_pnl=daily_pnl,
                weekly_pnl=weekly_pnl,
                consecutive_losses=consecutive,
                equity=effective_equity,
                state_age_s=state_age_s,
            )

        if self.current_locks(tenant_id=tenant_id):
            return _decision(False, REASON_MANUAL_BLOCK)

        if state.get("kill_switch"):
            return _decision(False, REASON_KILL_SWITCH)

        if stale:
            return _decision(False, REASON_STATE_STALE)

        if not carries_realized:
            # No publisher has ever recorded this account's realized state, so there is no
            # loss budget to enforce here — unlike a stale snapshot, which proves a publisher
            # exists and went blind. Entries are allowed and every guard input stays None, so
            # the risk surfaces report the limits as unmeasurable instead of healthy.
            return _decision(True, REASON_UNVERIFIED)

        policy = self._policy
        if not self._policy_explicit and tenant_id is not None:
            policy = resolve_tenant_policy(tenant_id)
            if policy is None:
                return _decision(False, REASON_POLICY_UNAVAILABLE)

        # --- Fail-closed guards -------------------------------------------------
        # The policy limits are fractions of account equity; without equity (or
        # without a recorded realized PnL) the budget cannot be verified, so new
        # entries are refused instead of being allowed against an unenforced limit.
        if effective_equity is None or effective_equity <= 0:
            return _decision(False, REASON_EQUITY_UNAVAILABLE)
        if daily_pnl is None:
            return _decision(False, REASON_DAILY_PNL_UNAVAILABLE)
        if weekly_pnl is None:
            return _decision(False, REASON_WEEKLY_PNL_UNAVAILABLE)
        if consecutive is None:
            return _decision(False, REASON_CONSECUTIVE_UNAVAILABLE)

        daily_fraction = _loss_fraction(daily_pnl, effective_equity)
        weekly_fraction = _loss_fraction(weekly_pnl, effective_equity)
        if daily_fraction is not None and daily_fraction >= abs(policy.max_daily_loss):
            return _decision(False, "daily_loss_limit_reached")
        if weekly_fraction is not None and weekly_fraction >= abs(policy.max_weekly_loss):
            return _decision(False, "weekly_loss_limit_reached")
        if consecutive >= policy.max_consecutive_losses:
            return _decision(False, "consecutive_loss_limit_reached")

        return _decision(True, "account_risk_allowed")

    async def record_trade_result(
        self,
        account_id: str,
        pnl: float,
        is_loss: bool,
        equity: float | None = None,
        tenant_id: int | None = None,
    ) -> None:
        """Incrementally record one realized trade result (absolute currency)."""
        state = dict(await self._load_state(account_id, tenant_id=tenant_id) or {})
        state["daily_pnl"] = _finite_number(state.get("daily_pnl")) or 0.0
        state["weekly_pnl"] = _finite_number(state.get("weekly_pnl")) or 0.0
        state["daily_pnl"] += pnl
        state["weekly_pnl"] += pnl
        if is_loss:
            state["consecutive_losses"] = int(state.get("consecutive_losses") or 0) + 1
        else:
            state["consecutive_losses"] = 0
        equity_value = _finite_number(equity)
        if equity_value is not None:
            state["equity"] = equity_value
        state["as_of"] = time.time()
        await self._save_state(account_id, state, tenant_id=tenant_id)

    async def publish_realized_state(
        self,
        account_id: str,
        *,
        daily_pnl: float,
        weekly_pnl: float,
        consecutive_losses: int,
        equity: float | None,
        tenant_id: int | None = None,
    ) -> None:
        """Publish an absolute realized snapshot (idempotent; safe to call every sync).

        Unlike :meth:`record_trade_result` this overwrites the totals instead of
        incrementing them, so re-running a sync over the same trade history
        cannot double count.

        ``equity`` may be ``None`` when the publisher exists but cannot read the
        account's equity. The record is still written: it proves a publisher is
        watching this account, so the guard refuses entries instead of mistaking
        silence for "nothing has ever measured this account".
        """
        state = dict(await self._load_state(account_id, tenant_id=tenant_id) or {})
        state["daily_pnl"] = float(daily_pnl)
        state["weekly_pnl"] = float(weekly_pnl)
        state["consecutive_losses"] = int(consecutive_losses)
        state["equity"] = _finite_number(equity)
        state["as_of"] = time.time()
        await self._save_state(account_id, state, tenant_id=tenant_id)

    async def reset_daily(self, account_id: str, tenant_id: int | None = None) -> None:
        state = dict(await self._load_state(account_id, tenant_id=tenant_id) or {})
        state["daily_pnl"] = 0.0
        state["consecutive_losses"] = 0
        state["kill_switch"] = False
        await self._save_state(account_id, state, tenant_id=tenant_id)

    async def activate_kill_switch(self, account_id: str, tenant_id: int | None = None) -> None:
        state = dict(await self._load_state(account_id, tenant_id=tenant_id) or {})
        state["kill_switch"] = True
        await self._save_state(account_id, state, tenant_id=tenant_id)

    async def deactivate_kill_switch(self, account_id: str, tenant_id: int | None = None) -> None:
        """Clear only the kill switch — the realized loss record must survive.

        ``reset_daily`` also zeroes ``daily_pnl`` and ``consecutive_losses``, which would
        silently refill the loss budget when an operator merely lifts the switch.
        """
        state = dict(await self._load_state(account_id, tenant_id=tenant_id) or {})
        state["kill_switch"] = False
        await self._save_state(account_id, state, tenant_id=tenant_id)
