"""stock_view: each stock's daily view and its intraday changes, kept as history.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stock_view",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("setup", sa.String(30), nullable=False),
        sa.Column("direction", sa.String(4), nullable=False),
        sa.Column("level", sa.Numeric(12, 2), nullable=False),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("signs_for", sa.SmallInteger(), nullable=False),
        sa.Column("signs_against", sa.SmallInteger(), nullable=False),
        sa.Column("confirm_met", sa.SmallInteger(), nullable=False),
        sa.Column("confirm_total", sa.SmallInteger(), nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("view", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("symbol", "kind", "as_of", name="uq_stock_view_symbol_kind_as_of"),
    )
    op.create_index("ix_stock_view_day_kind_setup", "stock_view", ["trade_date", "kind", "setup"])
    op.create_index("ix_stock_view_symbol_as_of", "stock_view", ["symbol", "as_of"])


def downgrade() -> None:
    op.drop_index("ix_stock_view_symbol_as_of", table_name="stock_view")
    op.drop_index("ix_stock_view_day_kind_setup", table_name="stock_view")
    op.drop_table("stock_view")
