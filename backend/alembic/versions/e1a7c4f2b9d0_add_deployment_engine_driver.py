"""add engine_driver and sidecar_metadata to strategy_deployments

Revision ID: e1a7c4f2b9d0
Revises: d9f6a3b8c2e1
Create Date: 2026-12-28 10:15:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e1a7c4f2b9d0"
down_revision: Union[str, Sequence[str], None] = "d9f6a3b8c2e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("strategy_deployments")}

    if "engine_driver" not in existing_cols:
        op.add_column(
            "strategy_deployments",
            sa.Column(
                "engine_driver",
                sa.String(length=32),
                nullable=False,
                server_default="native_oms",
            ),
        )
    if "sidecar_metadata" not in existing_cols:
        op.add_column(
            "strategy_deployments",
            sa.Column(
                "sidecar_metadata",
                sa.JSON(),
                nullable=False,
                server_default="{}",
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("strategy_deployments")}
    if "sidecar_metadata" in existing_cols:
        op.drop_column("strategy_deployments", "sidecar_metadata")
    if "engine_driver" in existing_cols:
        op.drop_column("strategy_deployments", "engine_driver")
