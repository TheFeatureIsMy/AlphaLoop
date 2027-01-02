"""Overview BFF schemas — Dashboard + Live Readiness + Global Status"""
from __future__ import annotations
from pydantic import BaseModel, Field, field_validator
from app.schemas.common import AvailableAction


def _coerce_ms(v) -> int:
    """Latency probes may return float / None; coerce to a safe int (ms).

    -1 is the contract's "not measured" sentinel (overview_aggregator already emits it); a probe
    that never answered must not become a 0 ms reading.
    """
    if v is None:
        return -1
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return -1


class AccountOverview(BaseModel):
    equity: float = 0
    # False when no balance was read; the equity above is then a placeholder, not a measurement.
    equity_known: bool = True
    currency: str = "USDT"
    today_pnl_pct: float = 0
    week_pnl_pct: float = 0
    max_drawdown_pct: float = 0
    # A return with no baseline is a placeholder, not a flat day.
    today_pnl_known: bool = True
    week_pnl_known: bool = True
    max_drawdown_known: bool = True
    # Null when there are too few daily samples for a meaningful Sharpe ratio.
    sharpe_ratio: float | None = None


class RuntimeOverview(BaseModel):
    running_strategies: int = 0
    open_positions: int = 0
    pending_orders: int = 0
    reconciling_count: int = 0
    # Breakdown of the two totals above, so a surface can say what it is counting instead of
    # implying every engine and every position is real money.
    running_live: int = 0
    running_paper: int = 0
    open_live: int = 0
    open_paper: int = 0
    # True while a container-backed dry-run is active: its trades live inside Freqtrade, which no
    # table here mirrors, so `open_positions` is a lower bound and must be rendered as "N+".
    open_positions_partial: bool = False
    # False when the counts could not be read; every count above is then a placeholder, not a
    # measured zero ("nothing is running" is a claim, and an unread database cannot make it).
    counts_known: bool = True


class RiskOverview(BaseModel):
    global_state: str = "normal"
    # The numeric fields stay numeric for every client; each one is a placeholder whenever its
    # `*_known` flag is false, so a surface that cannot read the flags still decodes while the
    # web renders "—" instead of a measured zero.
    daily_loss_remaining_pct: float = 0
    weekly_loss_remaining_pct: float = 0
    emergency_locked: bool = False
    daily_loss_remaining_known: bool = True
    weekly_loss_remaining_known: bool = True
    emergency_locked_known: bool = True
    reason_codes: list[str] = Field(default_factory=list)


class SystemOverview(BaseModel):
    live_readiness_state: str = "NOT_READY"
    fast_track_latency_ms: int = 0
    redis_rtt_ms: int = 0
    freqtrade_state: str = "unknown"
    exchange_state: str = "unknown"

    @field_validator("fast_track_latency_ms", "redis_rtt_ms", mode="before")
    @classmethod
    def _ms_int(cls, v):
        return _coerce_ms(v)


class RecentDecision(BaseModel):
    time: str = ""
    symbol: str = ""
    decision: str = ""
    reason_codes: list[str] = Field(default_factory=list)


class Alert(BaseModel):
    level: str = "info"
    title: str = ""
    symbol: str = ""
    time: str = ""


class DashboardResponse(BaseModel):
    state: str = "healthy"
    reason_codes: list[str] = Field(default_factory=list)
    available_actions: list[AvailableAction] = Field(default_factory=list)
    account: AccountOverview = Field(default_factory=AccountOverview)
    runtime: RuntimeOverview = Field(default_factory=RuntimeOverview)
    risk: RiskOverview = Field(default_factory=RiskOverview)
    system: SystemOverview = Field(default_factory=SystemOverview)
    recent_decisions: list[RecentDecision] = Field(default_factory=list)
    alerts: list[Alert] = Field(default_factory=list)


class ReadinessCheck(BaseModel):
    key: str
    label: str
    status: str = "unknown"  # healthy / warning / failed / unknown
    value: str = ""
    threshold: str = ""
    detail: str = ""
    group: str = "system"  # mode | strategy | capital | risk | system | execution


class LiveReadinessResponse(BaseModel):
    state: str = "NOT_READY"
    grand_status: str = "not_live"  # not_live / needs_config / needs_validation / paper_passed / ready_for_live
    score: int = 0
    reason_codes: list[str] = Field(default_factory=list)
    available_actions: list[AvailableAction] = Field(default_factory=list)
    can_start_paper: bool = False
    can_start_live_small: bool = False
    can_start_full_live: bool = False
    blocking_reasons: list[dict] = Field(default_factory=list)
    warnings: list[dict] = Field(default_factory=list)
    checks: list[ReadinessCheck] = Field(default_factory=list)

    # Selection context
    selected_mode: str = ""           # "paper" | "live_small" | "live_full"
    selected_strategy_id: str = ""
    selected_capital_pool_id: str = ""
    selected_exchange: str = ""

    # Available options for the iOS pickers
    available_strategies: list[dict] = Field(default_factory=list)
    available_capital_pools: list[dict] = Field(default_factory=list)
    available_exchanges: list[dict] = Field(default_factory=list)


class GlobalStatusResponse(BaseModel):
    system_state: str = "NOT_READY"
    risk_state: str = "normal"
    fast_track_latency_ms: int = 0
    freqtrade_state: str = "unknown"
    redis_rtt_ms: int = 0
    exchange_state: str = "unknown"
    # Realtime quote feed, independent of whether a trading provider is configured:
    # live / stale / unavailable / unknown.  exchange_state describes the trading
    # channel, so it must never be used to label the quotes on screen.
    market_data_state: str = "unknown"
    # Age in seconds of the newest cached quote; null when no quote is cached.
    market_data_age_s: float | None = None
    open_positions: int = 0
    # False when the count could not be read; `open_positions` is then a placeholder.
    open_positions_known: bool = True
    # True while a container-backed dry-run may hold positions this count cannot see.
    open_positions_partial: bool = False
    # Stays a bool for every client; a placeholder whenever `emergency_locked_known` is false.
    emergency_locked: bool = False
    emergency_locked_known: bool = True
    reason_codes: list[str] = Field(default_factory=list)

    @field_validator("fast_track_latency_ms", "redis_rtt_ms", mode="before")
    @classmethod
    def _ms_int(cls, v):
        return _coerce_ms(v)
