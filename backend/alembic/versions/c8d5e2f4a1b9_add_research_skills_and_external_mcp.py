"""add research_skills and external_mcp_servers tables with RLS

Revision ID: c8d5e2f4a1b9
Revises: b7e4c1d9a2f3
Create Date: 2026-12-27 20:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8d5e2f4a1b9"
down_revision: Union[str, Sequence[str], None] = "b7e4c1d9a2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RLS_TABLES = (
    ("research_skills", "tenant_isolation_research_skills"),
    ("external_mcp_servers", "tenant_isolation_external_mcp_servers"),
)


def upgrade() -> None:
    op.create_table(
        "research_skills",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=96), nullable=False),
        sa.Column("description", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("markets", sa.JSON(), nullable=False, server_default='["all"]'),
        sa.Column("tracks", sa.JSON(), nullable=False, server_default='["all"]'),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_research_skills_tenant_name"),
    )
    op.create_index("ix_research_skills_tenant_id", "research_skills", ["tenant_id"])

    op.create_table(
        "external_mcp_servers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("transport", sa.String(length=32), nullable=False, server_default="http_jsonrpc"),
        sa.Column("credentials_encrypted", sa.Text(), nullable=True),
        sa.Column("custom_headers", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("discovered_tools", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("auto_attach_tracks", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="untested"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_external_mcp_servers_tenant_name"),
    )
    op.create_index("ix_external_mcp_servers_tenant_id", "external_mcp_servers", ["tenant_id"])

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


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table, policy in reversed(RLS_TABLES):
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
            op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")

    op.drop_index("ix_external_mcp_servers_tenant_id", table_name="external_mcp_servers")
    op.drop_table("external_mcp_servers")

    op.drop_index("ix_research_skills_tenant_id", table_name="research_skills")
    op.drop_table("research_skills")
