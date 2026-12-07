"""add weekly_ai_postmortem table

Stores weekly AI Signal & Gatekeeper Post-Mortem reports and human-reviewable
prompt/threshold adjustment proposals generated every Friday after market close.

Revision ID: z2a3b4c5d6f7
Revises: c4d5e6f7a8b9
Create Date: 2026-12-07 13:32:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "z2a3b4c5d6f7"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "weekly_ai_postmortem",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("week_end", sa.Date(), nullable=False),
        sa.Column("regime_summary", sa.String(length=64), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("small_sample_warning", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("executive_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("gatekeeper_calibration", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("scanner_diagnostics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("proposed_adjustments", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("raw_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING_REVIEW"),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("cost_inr", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("correlation_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_weekly_ai_postmortem_week_start", "weekly_ai_postmortem", ["week_start"])
    op.create_index("ix_weekly_ai_postmortem_week_end", "weekly_ai_postmortem", ["week_end"])
    op.create_index("ix_weekly_ai_postmortem_correlation_id", "weekly_ai_postmortem", ["correlation_id"])
    op.create_index("ix_weekly_ai_postmortem_created_at", "weekly_ai_postmortem", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_weekly_ai_postmortem_created_at", table_name="weekly_ai_postmortem")
    op.drop_index("ix_weekly_ai_postmortem_correlation_id", table_name="weekly_ai_postmortem")
    op.drop_index("ix_weekly_ai_postmortem_week_end", table_name="weekly_ai_postmortem")
    op.drop_index("ix_weekly_ai_postmortem_week_start", table_name="weekly_ai_postmortem")
    op.drop_table("weekly_ai_postmortem")
