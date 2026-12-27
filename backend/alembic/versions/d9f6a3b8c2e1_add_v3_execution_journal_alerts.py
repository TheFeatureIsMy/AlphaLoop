"""add V3 strategy_deployments, portfolio_equity_snapshots, trade_journal_entries, price_alert_rules with RLS

Revision ID: d9f6a3b8c2e1
Revises: c8d5e2f4a1b9
Create Date: 2026-12-27 23:55:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d9f6a3b8c2e1"
down_revision: Union[str, Sequence[str], None] = "c8d5e2f4a1b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RLS_TABLES = (
    ("strategy_deployments", "tenant_isolation_strategy_deployments"),
    ("portfolio_equity_snapshots", "tenant_isolation_portfolio_equity_snapshots"),
    ("trade_journal_entries", "tenant_isolation_trade_journal_entries"),
    ("price_alert_rules", "tenant_isolation_price_alert_rules"),
)


def upgrade() -> None:
    op.create_table(
        "strategy_deployments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=True),
        sa.Column("strategy_version_id", sa.String(length=64), nullable=True),
        sa.Column("dsl_snapshot", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("symbols", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("timeframe", sa.String(length=16), nullable=False, server_default="1h"),
        sa.Column("broker_provider", sa.String(length=32), nullable=False, server_default="paper"),
        sa.Column("execution_mode", sa.String(length=24), nullable=False, server_default="paper"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("capital_budget", sa.Float(), nullable=False, server_default="10000"),
        sa.Column("risk_per_trade_pct", sa.Float(), nullable=False, server_default="1"),
        sa.Column("max_open_positions", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("stop_loss_pct", sa.Float(), nullable=False, server_default="3"),
        sa.Column("take_profit_pct", sa.Float(), nullable=False, server_default="6"),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_signal", sa.String(length=64), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("total_orders", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("realized_pnl", sa.Float(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_strategy_deployments_tenant_id", "strategy_deployments", ["tenant_id"])
    op.create_index("ix_strategy_deployments_status", "strategy_deployments", ["status"])

    op.create_table(
        "portfolio_equity_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("snapshot_date", sa.String(length=10), nullable=False),
        sa.Column("total_equity_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("broker_equity_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("paper_equity_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("daily_pnl_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("daily_return_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("drawdown_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("breakdown_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "snapshot_date", name="uq_equity_snapshot_tenant_date"),
    )
    op.create_index("ix_portfolio_equity_snapshots_tenant_id", "portfolio_equity_snapshots", ["tenant_id"])
    op.create_index("ix_portfolio_equity_snapshots_date", "portfolio_equity_snapshots", ["snapshot_date"])

    op.create_table(
        "trade_journal_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("trade_ref", sa.String(length=96), nullable=False),
        sa.Column("account_mode", sa.String(length=24), nullable=False, server_default="paper"),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=24), nullable=False, server_default="crypto"),
        sa.Column("side", sa.String(length=16), nullable=False, server_default="long"),
        sa.Column("entry_price", sa.Float(), nullable=False, server_default="0"),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("pnl_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("pnl_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("r_multiple", sa.Float(), nullable=True),
        sa.Column("mfe_pct", sa.Float(), nullable=True),
        sa.Column("mae_pct", sa.Float(), nullable=True),
        sa.Column("setup_tag", sa.String(length=64), nullable=True),
        sa.Column("mistake_tags", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("linked_research_run_id", sa.Integer(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trade_journal_entries_tenant_id", "trade_journal_entries", ["tenant_id"])
    op.create_index("ix_trade_journal_entries_trade_ref", "trade_journal_entries", ["trade_ref"])
    op.create_index("ix_trade_journal_entries_symbol", "trade_journal_entries", ["symbol"])

    op.create_table(
        "price_alert_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=24), nullable=False, server_default="crypto"),
        sa.Column("condition_type", sa.String(length=32), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("channels", sa.JSON(), nullable=False, server_default='["inbox"]'),
        sa.Column("note", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("cooldown_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("last_triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_observed_value", sa.Float(), nullable=True),
        sa.Column("trigger_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_price_alert_rules_tenant_id", "price_alert_rules", ["tenant_id"])
    op.create_index("ix_price_alert_rules_symbol", "price_alert_rules", ["symbol"])
    op.create_index("ix_price_alert_rules_enabled", "price_alert_rules", ["enabled"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table, policy in RLS_TABLES:
            op.execute(
                f"""
                CREATE POLICY {policy} ON {table}
                  USING (
                    tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int
                  )
                  WITH CHECK (
                    tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int
                  )
                """
            )
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(
                f"""
                DO $$
                BEGIN
                  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'alphaloop_app') THEN
                    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO alphaloop_app;
                    GRANT USAGE, SELECT ON SEQUENCE {table}_id_seq TO alphaloop_app;
                  END IF;
                  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'alphaloop_worker') THEN
                    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO alphaloop_worker;
                    GRANT USAGE, SELECT ON SEQUENCE {table}_id_seq TO alphaloop_worker;
                  END IF;
                END $$;
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table, policy in reversed(RLS_TABLES):
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
            op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")

    op.drop_index("ix_price_alert_rules_enabled", table_name="price_alert_rules")
    op.drop_index("ix_price_alert_rules_symbol", table_name="price_alert_rules")
    op.drop_index("ix_price_alert_rules_tenant_id", table_name="price_alert_rules")
    op.drop_table("price_alert_rules")

    op.drop_index("ix_trade_journal_entries_symbol", table_name="trade_journal_entries")
    op.drop_index("ix_trade_journal_entries_trade_ref", table_name="trade_journal_entries")
    op.drop_index("ix_trade_journal_entries_tenant_id", table_name="trade_journal_entries")
    op.drop_table("trade_journal_entries")

    op.drop_index("ix_portfolio_equity_snapshots_date", table_name="portfolio_equity_snapshots")
    op.drop_index("ix_portfolio_equity_snapshots_tenant_id", table_name="portfolio_equity_snapshots")
    op.drop_table("portfolio_equity_snapshots")

    op.drop_index("ix_strategy_deployments_status", table_name="strategy_deployments")
    op.drop_index("ix_strategy_deployments_tenant_id", table_name="strategy_deployments")
    op.drop_table("strategy_deployments")
