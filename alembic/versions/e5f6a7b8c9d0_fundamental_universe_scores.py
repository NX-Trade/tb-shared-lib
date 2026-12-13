"""fundamental_universe: parsed metrics, our market data, scores and flags per company.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fundamental_universe", sa.Column("metrics", postgresql.JSONB(), nullable=True))
    op.add_column("fundamental_universe", sa.Column("market", postgresql.JSONB(), nullable=True))
    op.add_column("fundamental_universe", sa.Column("scores", postgresql.JSONB(), nullable=True))
    op.add_column("fundamental_universe", sa.Column("red_flags", postgresql.JSONB(), nullable=True))
    op.add_column("fundamental_universe", sa.Column("green_flags", postgresql.JSONB(), nullable=True))
    op.add_column("fundamental_universe", sa.Column("composite_score", sa.Numeric(5, 1), nullable=True))
    op.add_column("fundamental_universe", sa.Column("trend_score", sa.Numeric(5, 1), nullable=True))
    op.add_column("fundamental_universe", sa.Column("scored_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_fundamental_universe_composite_score", "fundamental_universe", ["composite_score"])


def downgrade() -> None:
    op.drop_index("ix_fundamental_universe_composite_score", table_name="fundamental_universe")
    for col in ("scored_at", "trend_score", "composite_score", "green_flags", "red_flags", "scores", "market", "metrics"):
        op.drop_column("fundamental_universe", col)
