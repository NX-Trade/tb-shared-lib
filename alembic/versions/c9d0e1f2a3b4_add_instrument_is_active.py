"""instrument: is_active and delisted_on

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-16

Every existing row starts active; tb-collector's next instrument sync marks the stocks no longer listed.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c9d0e1f2a3b4"
down_revision: str | None = "b8c9d0e1f2a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "instrument",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column("instrument", sa.Column("delisted_on", sa.Date(), nullable=True))
    op.create_index("ix_instrument_is_active", "instrument", ["is_active"])


def downgrade() -> None:
    op.drop_index("ix_instrument_is_active", table_name="instrument")
    op.drop_column("instrument", "delisted_on")
    op.drop_column("instrument", "is_active")
