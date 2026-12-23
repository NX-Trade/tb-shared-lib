"""ai_call: one readable row per AI model attempt, with the stored Gemini calls copied in

Revision ID: b7d41e90c3fa
Revises: d0e1f2a3b4c5
Create Date: 2026-12-23

The copy gives the AI Requests page its history. Only what is known is filled: a filing's calls by their
``ann-`` correlation id, a signal check through ``agent_verdict``; anything else is UNKNOWN. Tokens and cost
exist only where a verdict stored them.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7d41e90c3fa"
down_revision: str | None = "d0e1f2a3b4c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COPY_GEMINI_CALLS = r"""
INSERT INTO ai_call (call_id, attempt, purpose, provider, model, symbol, signal_id, reference, status,
                     error_code, error_message, http_status, prompt_tokens, completion_tokens, cost_inr,
                     latency_ms, is_fallback, correlation_id, request_id, created_at)
SELECT coalesce(r.correlation_id, 'r' || r.request_id), 1,
       CASE WHEN r.correlation_id LIKE 'ann-%' THEN 'FILING'
            WHEN v.verdict_id IS NOT NULL THEN 'SIGNAL_CHECK' ELSE 'UNKNOWN' END,
       'GEMINI', coalesce(substring(r.api_endpoint from 'models/([^:/?]+)'), 'unknown'),
       v.symbol, v.signal_id,
       CASE WHEN r.correlation_id LIKE 'ann-%' THEN r.correlation_id END,
       CASE WHEN r.is_success = 1 THEN 'OK' ELSE 'ERROR' END,
       r.error_code, left(r.error_message, 500), r.http_status_code,
       CASE WHEN r.is_success = 1 THEN v.prompt_tokens END,
       CASE WHEN r.is_success = 1 THEN v.completion_tokens END,
       CASE WHEN r.is_success = 1 THEN v.cost_inr END,
       r.duration_ms, false, r.correlation_id, r.request_id,
       coalesce(r.request_timestamp, r.created_at, now())
FROM external_api_request r
LEFT JOIN LATERAL (
    SELECT a.verdict_id, a.symbol, a.signal_id, a.prompt_tokens, a.completion_tokens, a.cost_inr
    FROM agent_verdict a WHERE a.correlation_id = r.correlation_id LIMIT 1
) v ON true
WHERE r.api_provider = 5
"""


def upgrade() -> None:
    op.create_table(
        "ai_call",
        sa.Column("ai_call_id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("call_id", sa.String(36), nullable=False),
        sa.Column("attempt", sa.SmallInteger(), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("symbol", sa.String(30)),
        sa.Column(
            "signal_id",
            sa.Integer(),
            sa.ForeignKey("trading_signal.signal_id", ondelete="SET NULL"),
        ),
        sa.Column("reference", sa.String(64)),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("error_code", sa.String(50)),
        sa.Column("error_message", sa.String(500)),
        sa.Column("http_status", sa.Integer()),
        sa.Column("prompt_tokens", sa.Integer()),
        sa.Column("completion_tokens", sa.Integer()),
        sa.Column("thought_tokens", sa.Integer()),
        sa.Column("cost_inr", sa.Numeric(10, 4)),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("is_fallback", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("correlation_id", sa.String(36)),
        sa.Column("request_id", sa.BigInteger()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_ai_call_call_id", "ai_call", ["call_id"])
    op.create_index("ix_ai_call_signal_id", "ai_call", ["signal_id"])
    op.create_index("ix_ai_call_correlation_id", "ai_call", ["correlation_id"])
    op.create_index("ix_ai_call_created_at", "ai_call", ["created_at"])
    op.create_index("ix_ai_call_purpose_created_at", "ai_call", ["purpose", "created_at"])
    op.execute(COPY_GEMINI_CALLS)


def downgrade() -> None:
    op.drop_table("ai_call")
