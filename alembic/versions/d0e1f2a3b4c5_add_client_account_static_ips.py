"""client_account: static_ips

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-12-18

The IPs registered with the broker for order APIs (owner, 18 Dec 2026). Empty on every row: no check until set.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d0e1f2a3b4c5"
down_revision: str | None = "c9d0e1f2a3b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("client_account", sa.Column("static_ips", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("client_account", "static_ips")
