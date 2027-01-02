"""slippage attribution tenant rls

Revision ID: c3d4e5f6a7b8
Revises: b7e9c2a1f4d6
Create Date: 2027-01-01 05:40:00.000000

`slippage_attribution` carried no tenant column, so `GET /attribution/slippage`
returned the platform's last 100 execution-quality rows — signal prices, fill
prices and cost breakdowns — to any authenticated caller regardless of tenant.

Rows written before this migration keep `tenant_id IS NULL` and are therefore
invisible to every tenant-scoped session, which is the same treatment every
other tenant table gives legacy rows.  There is no backfill source: the table
stores a bare `trade_id` with no foreign key to a tenant-owned row.

Under the `alphaloop_app` role a caller whose token carries no `tid` can neither
read nor write this table, exactly as for every other RLS-enabled tenant table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b7e9c2a1f4d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "slippage_attribution"
POLICY = "tenant_isolation_slippage_attribution"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("tenant_id", sa.Integer(), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.create_foreign_key(
            f"fk_{TABLE}_tenant", TABLE, "tenants",
            ["tenant_id"], ["id"], ondelete="SET NULL",
        )
    op.create_index(f"ix_{TABLE}_tenant_id", TABLE, ["tenant_id"])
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
    op.drop_index(f"ix_{TABLE}_tenant_id", table_name=TABLE)
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint(f"fk_{TABLE}_tenant", TABLE, type_="foreignkey")
    op.drop_column(TABLE, "tenant_id")
