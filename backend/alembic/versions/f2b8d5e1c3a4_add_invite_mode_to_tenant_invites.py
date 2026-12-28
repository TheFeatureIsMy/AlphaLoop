"""add invite_mode to tenant_invites for independent-tenant vs team-join invites

Revision ID: f2b8d5e1c3a4
Revises: e1a7c4f2b9d0
Create Date: 2026-12-28 10:48:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f2b8d5e1c3a4"
down_revision: Union[str, Sequence[str], None] = "e1a7c4f2b9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("tenant_invites")}
    if "invite_mode" not in existing_cols:
        op.add_column(
            "tenant_invites",
            sa.Column(
                "invite_mode",
                sa.String(length=24),
                nullable=False,
                server_default="join_tenant",
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("tenant_invites")}
    if "invite_mode" in existing_cols:
        op.drop_column("tenant_invites", "invite_mode")
