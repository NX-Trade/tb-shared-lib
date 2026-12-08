"""add execution_attempt table

One row per (signal, account) attempt to trade and per broker refusal, so a skipped or
rejected signal says why (tb-ai-brain backlog I1).

Revision ID: 62f86b5fc525
Revises: z2a3b4c5d6f7
Create Date: 2026-12-08 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "62f86b5fc525"
down_revision: Union[str, None] = "z2a3b4c5d6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "execution_attempt",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("signal_id", sa.Integer(), nullable=True),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("strategy_name", sa.String(length=50), nullable=True),
        sa.Column("symbol", sa.String(length=60), nullable=True),
        sa.Column("side", sa.String(length=4), nullable=True),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("outcome", sa.String(length=10), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["signal_id"], ["trading_signal.signal_id"]),
        sa.ForeignKeyConstraint(["account_id"], ["client_account.account_id"]),
        sa.ForeignKeyConstraint(["order_id"], ["trading_order.order_id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_execution_attempt_created_at", "execution_attempt", ["created_at"])
    op.create_index("ix_execution_attempt_signal_account", "execution_attempt", ["signal_id", "account_id"])
    op.create_index("ix_execution_attempt_account_created", "execution_attempt", ["account_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_execution_attempt_account_created", table_name="execution_attempt")
    op.drop_index("ix_execution_attempt_signal_account", table_name="execution_attempt")
    op.drop_index("ix_execution_attempt_created_at", table_name="execution_attempt")
    op.drop_table("execution_attempt")
