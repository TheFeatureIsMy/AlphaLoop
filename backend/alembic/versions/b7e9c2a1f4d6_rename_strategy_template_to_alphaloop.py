"""rename fixed_strategy_template default to AlphaLoopUniversalStrategy.py

Revision ID: b7e9c2a1f4d6
Revises: a3c9e7d1f5b2
Create Date: 2026-12-29 13:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7e9c2a1f4d6"
down_revision: Union[str, Sequence[str], None] = "a3c9e7d1f5b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE freqtrade_runs "
        "SET fixed_strategy_template = 'AlphaLoopUniversalStrategy.py' "
        "WHERE fixed_strategy_template = 'PulseDeskUniversalStrategy.py'"
    )
    with op.batch_alter_table("freqtrade_runs") as batch_op:
        batch_op.alter_column(
            "fixed_strategy_template",
            existing_type=sa.String(length=128),
            server_default="AlphaLoopUniversalStrategy.py",
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("freqtrade_runs") as batch_op:
        batch_op.alter_column(
            "fixed_strategy_template",
            existing_type=sa.String(length=128),
            server_default="PulseDeskUniversalStrategy.py",
            existing_nullable=False,
        )
    op.execute(
        "UPDATE freqtrade_runs "
        "SET fixed_strategy_template = 'PulseDeskUniversalStrategy.py' "
        "WHERE fixed_strategy_template = 'AlphaLoopUniversalStrategy.py'"
    )