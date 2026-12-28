"""AlphaLoop V3 unified execution, portfolio equity, trading journal, and price alert ORM models."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StrategyDeployment(Base):
    """Managed live/demo/paper automated execution of a StrategyVersion on any unified broker."""

    __tablename__ = "strategy_deployments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(128), nullable=False)
    strategy_id = Column(String(64), nullable=True, index=True)
    strategy_version_id = Column(String(64), nullable=True, index=True)
    dsl_snapshot = Column(JSON, nullable=False, default=dict)
    symbols = Column(JSON, nullable=False, default=list)  # e.g. ["BTC/USDT", "NVDA"]
    timeframe = Column(String(16), nullable=False, default="1h")
    broker_provider = Column(String(32), nullable=False, default="paper")  # paper | okx | alpaca | futu | longport | qmt_bridge
    execution_mode = Column(String(24), nullable=False, default="paper")  # paper | broker_demo | live
    engine_driver = Column(String(32), nullable=False, default="native_oms", server_default="native_oms")  # native_oms | nautilus_sidecar
    sidecar_metadata = Column(JSON, nullable=False, default=dict)
    status = Column(String(24), nullable=False, default="active", index=True)  # active | paused | stopped
    capital_budget = Column(Float, nullable=False, default=10000.0)
    risk_per_trade_pct = Column(Float, nullable=False, default=1.0)
    max_open_positions = Column(Integer, nullable=False, default=3)
    stop_loss_pct = Column(Float, nullable=False, default=3.0)
    take_profit_pct = Column(Float, nullable=False, default=6.0)
    last_evaluated_at = Column(DateTime(timezone=True), nullable=True)
    last_signal = Column(String(64), nullable=True)
    last_error = Column(Text, nullable=True)
    total_orders = Column(Integer, nullable=False, default=0)
    realized_pnl = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class PortfolioEquitySnapshot(Base):
    """Daily unified multi-market USD equity snapshot per tenant."""

    __tablename__ = "portfolio_equity_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "snapshot_date", name="uq_equity_snapshot_tenant_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    snapshot_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    total_equity_usd = Column(Float, nullable=False, default=0.0)
    broker_equity_usd = Column(Float, nullable=False, default=0.0)
    paper_equity_usd = Column(Float, nullable=False, default=0.0)
    daily_pnl_usd = Column(Float, nullable=False, default=0.0)
    daily_return_pct = Column(Float, nullable=False, default=0.0)
    drawdown_pct = Column(Float, nullable=False, default=0.0)
    breakdown_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class TradeJournalEntry(Base):
    """Post-trade review entry with setup/mistake tags, MFE/MAE, R-multiple, and research link."""

    __tablename__ = "trade_journal_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    trade_ref = Column(String(96), nullable=False, index=True)  # e.g. paper:<uuid> or broker:okx:<id>
    account_mode = Column(String(24), nullable=False, default="paper")  # paper | broker_demo | live
    symbol = Column(String(32), nullable=False, index=True)
    market = Column(String(24), nullable=False, default="crypto")
    side = Column(String(16), nullable=False, default="long")
    entry_price = Column(Float, nullable=False, default=0.0)
    exit_price = Column(Float, nullable=True)
    pnl_usd = Column(Float, nullable=False, default=0.0)
    pnl_pct = Column(Float, nullable=False, default=0.0)
    r_multiple = Column(Float, nullable=True)
    mfe_pct = Column(Float, nullable=True)
    mae_pct = Column(Float, nullable=True)
    setup_tag = Column(String(64), nullable=True)
    mistake_tags = Column(JSON, nullable=False, default=list)
    notes = Column(Text, nullable=False, default="")
    linked_research_run_id = Column(Integer, nullable=True)
    closed_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class PriceAlertRule(Base):
    """Custom real-time price, technical indicator, or account drawdown alert rule."""

    __tablename__ = "price_alert_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    market = Column(String(24), nullable=False, default="crypto")
    condition_type = Column(String(32), nullable=False)  # price_above | price_below | change_pct_above | change_pct_below | rsi_below | rsi_above | drawdown_above
    threshold = Column(Float, nullable=False)
    channels = Column(JSON, nullable=False, default=lambda: ["inbox"])  # dingtalk | wecom | wxpusher | telegram | inbox
    note = Column(String(256), nullable=False, default="")
    enabled = Column(Boolean, nullable=False, default=True, index=True)
    cooldown_minutes = Column(Integer, nullable=False, default=30)
    last_triggered_at = Column(DateTime(timezone=True), nullable=True)
    last_observed_value = Column(Float, nullable=True)
    trigger_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)
