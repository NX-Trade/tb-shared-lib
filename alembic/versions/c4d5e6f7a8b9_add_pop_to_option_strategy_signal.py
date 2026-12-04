"""Add pop column to option_strategy_signal.

- ``pop``: Probability of Profit (0..1 fraction, e.g. 0.6250) persisted directly
  alongside max_profit, max_loss, risk_reward_ratio, and margin_required_approx.

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-12-01 13:22:00.000000

"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, None] = "b3c4d5e6f7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "option_strategy_signal",
        sa.Column("pop", sa.Numeric(precision=5, scale=4), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("option_strategy_signal", "pop")
