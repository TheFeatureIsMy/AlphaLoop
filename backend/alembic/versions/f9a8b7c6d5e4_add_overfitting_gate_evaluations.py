"""add overfitting_gate_evaluations table with tenant RLS

Revision ID: f9a8b7c6d5e4
Revises: c3d4e5f6a7b8
Create Date: 2027-01-02 22:00:00.000000

Persists 5-pillar anti-overfitting gate evaluations (rolling WF, Monte Carlo,
DSR, PBO/CSCV, 2D parameter plateau) bound to a strategy's canonical ``dsl_hash``
so StrategyPromotionService, LiveSmall preconditions, and live deployments can
enforce a fail-closed hard gate across all strategy sources.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


revision: str = "f9a8b7c6d5e4"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "overfitting_gate_evaluations"
POLICY = "tenant_isolation_overfitting_gate_evaluations"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", PG_UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "strategy_id",
            PG_UUID(as_uuid=True),
            sa.ForeignKey("strategies_v2.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "strategy_version_id",
            PG_UUID(as_uuid=True),
            sa.ForeignKey("strategy_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("dsl_hash", sa.String(128), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(32), nullable=False, server_default="FAILED"),
        sa.Column("verdict", sa.String(32), nullable=False, server_default="OVERFIT_RISK"),
        sa.Column("data_source_mode", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("timeframe", sa.String(16), nullable=False, server_default="1d"),
        sa.Column("n_trials", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("summary_metrics", sa.JSON(), nullable=False),
        sa.Column("blocking_reasons", sa.JSON(), nullable=False),
        sa.Column("report_payload", sa.JSON(), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(f"ix_{TABLE}_tenant_id", TABLE, ["tenant_id"])
    op.create_index(f"ix_{TABLE}_strategy_id", TABLE, ["strategy_id"])
    op.create_index(f"ix_{TABLE}_strategy_version_id", TABLE, ["strategy_version_id"])
    op.create_index(f"ix_{TABLE}_dsl_hash", TABLE, ["dsl_hash"])
    op.create_index("idx_overfitting_gate_dsl_eval", TABLE, ["dsl_hash", "evaluated_at"])
    op.create_index("idx_overfitting_gate_ver_eval", TABLE, ["strategy_version_id", "evaluated_at"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            f"""
            CREATE POLICY {POLICY} ON {TABLE}
              USING (
                tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int
              )
              WITH CHECK (
                tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int
              )
            """
        )
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS {POLICY} ON {TABLE}")
    op.drop_index("idx_overfitting_gate_ver_eval", table_name=TABLE)
    op.drop_index("idx_overfitting_gate_dsl_eval", table_name=TABLE)
    op.drop_index(f"ix_{TABLE}_dsl_hash", table_name=TABLE)
    op.drop_index(f"ix_{TABLE}_strategy_version_id", table_name=TABLE)
    op.drop_index(f"ix_{TABLE}_strategy_id", table_name=TABLE)
    op.drop_index(f"ix_{TABLE}_tenant_id", table_name=TABLE)
    op.drop_table(TABLE)
