"""Risk BFF schemas"""
from __future__ import annotations
from datetime import datetime
from pydantic import BaseModel, Field
from app.schemas.common import AvailableAction


class RiskGuard(BaseModel):
    key: str
    label: str
    # None = the guard cannot be evaluated (no realized PnL / no equity); it is
    # never rendered as 0 consumed or a healthy full budget.
    current_value: float | None = None
    limit_value: float = 0
    remaining_pct: float | None = None
    status: str = "healthy"
    reason_codes: list[str] = Field(default_factory=list)


class RiskOverviewResponse(BaseModel):
    state: str = "normal"
    reason_codes: list[str] = Field(default_factory=list)
    available_actions: list[AvailableAction] = Field(default_factory=list)
    account_state: str = "normal"
    # None = unknown (data source unavailable); never reported as "not locked".
    emergency_locked: bool | None = None
    guards: list[RiskGuard] = Field(default_factory=list)
    active_locks: list[dict] = Field(default_factory=list)
    # Seconds since the realized snapshot was measured; None when nothing is recorded.
    state_age_s: float | None = None


class StopLevel(BaseModel):
    raw_structure_stop: float | None = None
    last_known_good_stop: float | None = None
    secure_runtime_stop: float | None = None
    exchange_protective_stop: float | None = None
    volatility_locked: bool = False


class PositionStop(BaseModel):
    position_id: str
    symbol: str
    side: str
    entry_price: float
    current_price: float
    stops: StopLevel = Field(default_factory=StopLevel)
    stop_update_allowed: bool = True
    reason_codes: list[str] = Field(default_factory=list)


class StopProtectionResponse(BaseModel):
    state: str = "healthy"
    reason_codes: list[str] = Field(default_factory=list)
    available_actions: list[AvailableAction] = Field(default_factory=list)
    positions: list[PositionStop] = Field(default_factory=list)
    volatility_locks: list[dict] = Field(default_factory=list)


class CircuitBreakerRecord(BaseModel):
    id: str
    type: str  # emergency_stop / kill_switch / daily_loss_lock / weekly_loss_lock / manual_force_close / system_safe_mode
    account_id: str = ""
    strategy_id: str = ""
    reason_codes: list[str] = Field(default_factory=list)
    related_command_id: str | None = None
    related_reconciliation_id: str | None = None
    created_at: datetime | None = None
    resolved: bool = False


class CircuitBreakersResponse(BaseModel):
    state: str = "healthy"
    reason_codes: list[str] = Field(default_factory=list)
    records: list[CircuitBreakerRecord] = Field(default_factory=list)
    total_count: int = 0


class EnforcedRiskLimits(BaseModel):
    """The limits the firewall actually enforces.

    A stored threshold that is unusable (<= 0 or non-finite) is reported verbatim
    by the thresholds above but enforced as the DSL default, so clients must read
    these to know what is in force.
    """

    daily_loss_limit: float
    weekly_loss_limit: float
    consecutive_losses_limit: int


class RiskRulesResponse(BaseModel):
    daily_loss_limit: float
    weekly_loss_limit: float
    consecutive_losses_limit: int
    max_drawdown: float
    correlation_threshold: float
    kill_switch: dict  # {threshold, active}
    enforced: EnforcedRiskLimits | None = None


class ResolveResponse(BaseModel):
    status: str
    resolved_event_id: str | None = None
    reason_codes: list[str] = Field(default_factory=list)
