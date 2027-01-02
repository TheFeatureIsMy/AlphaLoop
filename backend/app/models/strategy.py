import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, Integer, String, Float, JSON, DateTime, Text, ForeignKey
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship
from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def resolve_stored_win_rate_pct(stored, result, total_trades):
    """Resolve a stored BacktestRun.win_rate to the persisted PERCENT convention.

    Rows written before the percent convention hold wins/closed (0-1), so a stored value in
    (0, 1] is ambiguous on its own. The run's own trade list decides: whichever reading
    implies the win count those trades actually contain is the real one. Nothing is written
    back — a legacy row is rescaled in memory only — and a value that cannot be decided is
    reported as ambiguous rather than guessed.
    """
    try:
        value = None if stored is None else float(stored)
    except (TypeError, ValueError):
        return stored, "unknown"
    if value is None or value != value:
        return stored, "unknown"
    if not 0.0 < value <= 1.0:
        return value, "measured"

    trades = result.get("trades") if isinstance(result, dict) else None
    if not isinstance(trades, list) or not trades:
        return value, "ambiguous"

    closed = len(trades)
    try:
        declared = int(total_trades or 0)
    except (TypeError, ValueError):
        declared = 0
    if declared not in (0, closed):
        return value, "ambiguous"

    wins = 0
    for trade in trades:
        if not isinstance(trade, dict):
            return value, "ambiguous"
        try:
            if float(trade.get("profit")) > 0:
                wins += 1
        except (TypeError, ValueError):
            return value, "ambiguous"

    fraction_matches = abs(value * closed - wins) <= 0.5
    percent_matches = abs(value / 100.0 * closed - wins) <= 0.5
    if fraction_matches and not percent_matches:
        return value * 100.0, "legacy_rescaled"
    if percent_matches and not fraction_matches:
        return value, "measured"
    return value, "ambiguous"


class Strategy(Base):
    __tablename__ = "strategies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False)
    type = Column(String, nullable=False, default="ma_cross")
    parameters = Column(JSON, default=dict)
    source = Column(String, default="manual")
    market = Column(String, default="crypto")
    exchange = Column(String, default="binance")
    version = Column(Integer, default=1)
    status = Column(String, default="draft")
    sharpe_ratio = Column(Float, nullable=True)
    max_drawdown = Column(Float, nullable=True)
    tags = Column(JSON, default=[])
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)


class RiskEvent(Base):
    __tablename__ = "risk_events"

    tenant_id = Column(
        Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    event_type = Column(String, nullable=False)
    strategy_id = Column(Integer, nullable=True)
    market = Column(String, default="crypto")
    severity = Column(String, nullable=False)
    description = Column(String, nullable=True)
    action_taken = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class CorrelationSnapshot(Base):
    __tablename__ = "correlation_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol_a = Column(String, nullable=False)
    symbol_b = Column(String, nullable=False)
    market = Column(String, default="crypto")
    correlation = Column(Float, nullable=False)
    window_days = Column(Integer, default=30)
    alert_level = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class AttributionReport(Base):
    __tablename__ = "attribution_reports"

    tenant_id = Column(
        Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(Integer, nullable=False)
    strategy_id = Column(Integer, nullable=True)
    feature_contributions = Column(JSON, default=dict)
    top_loss_factors = Column(JSON, default=list)
    market_context = Column(JSON, default=dict)
    summary = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class SlippageAttribution(Base):
    __tablename__ = "slippage_attribution"

    tenant_id = Column(
        Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(Integer, nullable=False)
    signal_price = Column(Float, nullable=False)
    filled_price = Column(Float, nullable=False)
    execution_slippage = Column(Float, nullable=False)
    spread_cost = Column(Float, default=0)
    market_impact = Column(Float, default=0)
    latency_cost = Column(Float, default=0)
    slippage_pct = Column(Float, nullable=False)
    diagnosis = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class SentimentData(Base):
    __tablename__ = "sentiment_data"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String, nullable=False)
    market = Column(String, default="crypto")
    source = Column(String, nullable=False)
    score = Column(Float, nullable=False)
    raw_text = Column(String, nullable=True)
    model = Column(String, default="finbert")
    timestamp = Column(DateTime, default=_utcnow)


class PortfolioStressTest(Base):
    __tablename__ = "portfolio_stress_tests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1)
    market = Column(String, default="crypto")
    scenario = Column(String, nullable=False)
    portfolio_var_95 = Column(Float, nullable=False)
    portfolio_cvar = Column(Float, nullable=False)
    max_potential_drawdown = Column(Float, nullable=False)
    concentration_risk = Column(JSON, default=dict)
    recommendations = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    strategy_id = Column(Integer, nullable=False, index=True)
    strategy_version_id = Column(String, nullable=True, index=True)
    command_id = Column(String, nullable=True, index=True)
    dsl_hash = Column(String, nullable=True)
    strategy_uuid = Column(PG_UUID(as_uuid=True), nullable=True, index=True)
    strategy_version_uuid = Column(PG_UUID(as_uuid=True), nullable=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    status = Column(String, nullable=False, default="pending")
    start_date = Column(String, nullable=False)
    end_date = Column(String, nullable=False)
    initial_capital = Column(Float, nullable=False)
    symbols = Column(JSON, default=list)
    config = Column(JSON, default=dict)
    result = Column(JSON, default=dict)
    sharpe_ratio = Column(Float, default=0)
    max_drawdown = Column(Float, default=0)
    _win_rate = Column("win_rate", Float, default=0)
    total_return = Column(Float, default=0)
    profit_factor = Column(Float, default=0)
    total_trades = Column(Integer, default=0)
    data_source = Column(JSON, default=dict)
    error_message = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utcnow)
    completed_at = Column(DateTime, nullable=True)

    # Read-only marker for a stored win rate whose unit the run's own trades cannot decide.
    @property
    def win_rate_unit_ambiguous(self):
        return self._resolved_win_rate()[1] == "ambiguous"

    def _resolved_win_rate(self):
        stored = self._win_rate
        cached = self.__dict__.get("_win_rate_resolution")
        if cached is None or cached[0] != stored:
            cached = (stored, *resolve_stored_win_rate_pct(stored, self.result, self.total_trades))
            self.__dict__["_win_rate_resolution"] = cached
        return cached[1], cached[2]

    @property
    def win_rate(self):
        return self._resolved_win_rate()[0]

    @win_rate.setter
    def win_rate(self, value):
        self._win_rate = value
        self.__dict__.pop("_win_rate_resolution", None)


class NotificationRecord(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    type = Column(String, nullable=False, default="system")
    title = Column(String, nullable=False)
    message = Column(String, nullable=False)
    is_read = Column(Integer, default=0)
    created_at = Column(DateTime, default=_utcnow)


class CanvasWorkflow(Base):
    __tablename__ = "canvas_workflows"

    tenant_id = Column(
        Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    id = Column(String, primary_key=True, default=lambda: str(__import__('uuid').uuid4()))
    strategy_id = Column(Integer, ForeignKey("strategies.id"), nullable=False, index=True)
    graph_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    strategy = relationship("Strategy", backref="canvas_workflows")
