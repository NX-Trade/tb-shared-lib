"""weekly_recap: the weekly market recap, one row per week

Revision ID: c1d2e3f4a5b6
Revises: b7d41e90c3fa
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c1d2e3f4a5b6"
down_revision: str | None = "b7d41e90c3fa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "weekly_recap",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("week_start", sa.Date(), nullable=False, unique=True),
        sa.Column("week_end", sa.Date(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="DRAFT"),
        sa.Column("is_backfill", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("degraded", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("error_code", sa.String(64)),
        sa.Column("facts", postgresql.JSONB(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column("hidden_stories", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("model_name", sa.String(100)),
        sa.Column("prompt_version", sa.String(16)),
        sa.Column("prompt_tokens", sa.Integer()),
        sa.Column("completion_tokens", sa.Integer()),
        sa.Column("cost_inr", sa.Float()),
        sa.Column("requested_by", sa.Text()),
        sa.Column("generated_at", timestamp, nullable=False),
        sa.Column("publish_at", timestamp, nullable=False),
        sa.Column("approved_at", timestamp),
        sa.Column("approved_by", sa.Text()),
        sa.Column("published_at", timestamp),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("weekly_recap")
