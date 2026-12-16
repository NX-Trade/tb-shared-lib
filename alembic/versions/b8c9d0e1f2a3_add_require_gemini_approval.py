"""client_account: require_gemini_approval, equity intraday / positional switches, commodity options switch

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b8c9d0e1f2a3"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


COLUMNS = (
    ("require_gemini_approval", "true"),
    ("is_equity_intraday_enabled", "true"),
    ("is_equity_positional_enabled", "true"),
    ("is_commodity_option_trade_enabled", "false"),
)


def upgrade() -> None:
    for name, default in COLUMNS:
        op.add_column(
            "client_account",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.text(default)),
        )


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("client_account", name)
