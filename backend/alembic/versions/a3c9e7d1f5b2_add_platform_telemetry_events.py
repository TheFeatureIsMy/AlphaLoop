"""add platform_telemetry_events table for superadmin observability

Revision ID: a3c9e7d1f5b2
Revises: f2b8d5e1c3a4
Create Date: 2026-12-28 11:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a3c9e7d1f5b2"
down_revision: Union[str, Sequence[str], None] = "f2b8d5e1c3a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("platform_telemetry_events"):
        op.create_table(
            "platform_telemetry_events",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("event_kind", sa.String(length=24), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("username", sa.String(length=64), nullable=True),
            sa.Column("tenant_id", sa.Integer(), nullable=True),
            sa.Column("feature_key", sa.String(length=48), nullable=False, server_default="other"),
            sa.Column("method", sa.String(length=12), nullable=True),
            sa.Column("path", sa.String(length=256), nullable=True),
            sa.Column("status_code", sa.Integer(), nullable=True),
            sa.Column("latency_ms", sa.Integer(), nullable=True),
            sa.Column("error_code", sa.String(length=64), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("client_route", sa.String(length=256), nullable=True),
            sa.Column("user_agent", sa.String(length=256), nullable=True),
            sa.Column("ip_address", sa.String(length=64), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_platform_telemetry_events_created_at", "platform_telemetry_events", ["created_at"])
        op.create_index("ix_platform_telemetry_events_event_kind", "platform_telemetry_events", ["event_kind"])
        op.create_index("ix_platform_telemetry_events_user_id", "platform_telemetry_events", ["user_id"])
        op.create_index("ix_platform_telemetry_events_tenant_id", "platform_telemetry_events", ["tenant_id"])
        op.create_index("ix_platform_telemetry_events_feature_key", "platform_telemetry_events", ["feature_key"])
        op.create_index("ix_platform_telemetry_events_status_code", "platform_telemetry_events", ["status_code"])
        op.create_index("ix_platform_telemetry_kind_created", "platform_telemetry_events", ["event_kind", "created_at"])
        op.create_index("ix_platform_telemetry_user_created", "platform_telemetry_events", ["user_id", "created_at"])
        op.create_index("ix_platform_telemetry_feature_created", "platform_telemetry_events", ["feature_key", "created_at"])

    if bind.dialect.name == "postgresql":
        op.execute(
            """
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'alphaloop_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE platform_telemetry_events TO alphaloop_app;
                GRANT USAGE, SELECT ON SEQUENCE platform_telemetry_events_id_seq TO alphaloop_app;
              END IF;
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'alphaloop_worker') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE platform_telemetry_events TO alphaloop_worker;
                GRANT USAGE, SELECT ON SEQUENCE platform_telemetry_events_id_seq TO alphaloop_worker;
              END IF;
            END $$;
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("platform_telemetry_events"):
        op.drop_table("platform_telemetry_events")
