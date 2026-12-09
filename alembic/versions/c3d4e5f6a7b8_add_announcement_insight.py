"""Add announcement_insight: Gemini's structured reading of each corporate announcement's PDF.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "announcement_insight",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("seq_id", sa.String(length=50), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("announcement_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("category", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=True),
        sa.Column("direction", sa.String(length=10), nullable=True),
        sa.Column("materiality", sa.String(length=8), nullable=True),
        sa.Column("headline", sa.Text(), nullable=True),
        sa.Column("order_value_cr", sa.Numeric(16, 2), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("pdf_chars", sa.Integer(), nullable=True),
        sa.Column("pdf_text", sa.Text(), nullable=True),
        sa.Column("model_name", sa.String(length=64), nullable=True),
        sa.Column("prompt_version", sa.String(length=16), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("seq_id"),
    )
    op.create_index("ix_announcement_insight_symbol", "announcement_insight", ["symbol"])
    op.create_index(
        "ix_announcement_insight_announcement_date", "announcement_insight", ["announcement_date"]
    )
    op.create_index("ix_announcement_insight_event_type", "announcement_insight", ["event_type"])
    op.create_index("ix_announcement_insight_status", "announcement_insight", ["status"])


def downgrade() -> None:
    op.drop_index("ix_announcement_insight_status", table_name="announcement_insight")
    op.drop_index("ix_announcement_insight_event_type", table_name="announcement_insight")
    op.drop_index("ix_announcement_insight_announcement_date", table_name="announcement_insight")
    op.drop_index("ix_announcement_insight_symbol", table_name="announcement_insight")
    op.drop_table("announcement_insight")
