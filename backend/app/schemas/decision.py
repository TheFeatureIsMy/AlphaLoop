from __future__ import annotations
from typing import Any, Optional
from pydantic import BaseModel


class EvaluateRequest(BaseModel):
    strategy_id: str
    dsl: dict[str, Any]
    account_id: str
    exchange: str = "binance"
    symbol: str
    timeframe: str = "5m"


class SnapshotResponse(BaseModel):
    snapshot_id: str
    strategy_id: str
    symbol: str
    timeframe: str
    decision: str
    reason_codes: list[str]
    execution_plan: dict[str, Any]
    generated_at: str
    valid_until: str


class RiskStateResponse(BaseModel):
    allowed: bool
    decision: str
    reason_code: str
    # None = never recorded / unknown. Unknown is never reported as 0.0.
    daily_pnl: Optional[float] = None
    weekly_pnl: Optional[float] = None
    consecutive_losses: Optional[int] = None
    # Account equity the loss fractions are measured against (None when unknown).
    equity: Optional[float] = None


class KillSwitchRequest(BaseModel):
    activate: bool = True
