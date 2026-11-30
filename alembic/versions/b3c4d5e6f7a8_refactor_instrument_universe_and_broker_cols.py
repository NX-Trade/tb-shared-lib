"""Refactor instrument table: broker symbols and index universe flags.

- Remove ``ib_symbol`` (IB integration retired for instrument lookup).
- Add ``upstox_symbol`` (nullable, indexed).
- Rename ``angelone_token`` -> ``angelone_symbol`` (index updated to match).
- Add ``is_nifty_next50``, ``is_mid_cap``, and ``is_small_cap`` (SmallInteger, default 0).

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-11-30 20:55:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3c4d5e6f7a8"
down_revision: Union[str, None] = "a2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("instrument", sa.Column("upstox_symbol", sa.String(length=50), nullable=True))
    op.create_index(op.f("ix_instrument_upstox_symbol"), "instrument", ["upstox_symbol"], unique=False)

    op.drop_index(op.f("ix_instrument_angelone_token"), table_name="instrument")
    op.alter_column(
        "instrument",
        "angelone_token",
        new_column_name="angelone_symbol",
        existing_type=sa.String(length=20),
        existing_nullable=True,
    )
    op.create_index(op.f("ix_instrument_angelone_symbol"), "instrument", ["angelone_symbol"], unique=False)

    op.add_column(
        "instrument",
        sa.Column("is_nifty_next50", sa.SmallInteger(), server_default="0", nullable=True),
    )
    op.add_column(
        "instrument",
        sa.Column("is_mid_cap", sa.SmallInteger(), server_default="0", nullable=True),
    )
    op.add_column(
        "instrument",
        sa.Column("is_small_cap", sa.SmallInteger(), server_default="0", nullable=True),
    )

    op.drop_index(op.f("ix_instrument_ib_symbol"), table_name="instrument")
    op.drop_column("instrument", "ib_symbol")


def downgrade() -> None:
    op.add_column(
        "instrument",
        sa.Column("ib_symbol", sa.String(length=20), server_default="", nullable=False),
    )
    op.create_index(op.f("ix_instrument_ib_symbol"), "instrument", ["ib_symbol"], unique=False)

    op.drop_column("instrument", "is_small_cap")
    op.drop_column("instrument", "is_mid_cap")
    op.drop_column("instrument", "is_nifty_next50")

    op.drop_index(op.f("ix_instrument_angelone_symbol"), table_name="instrument")
    op.alter_column(
        "instrument",
        "angelone_symbol",
        new_column_name="angelone_token",
        existing_type=sa.String(length=20),
        existing_nullable=True,
    )
    op.create_index(op.f("ix_instrument_angelone_token"), "instrument", ["angelone_token"], unique=False)

    op.drop_index(op.f("ix_instrument_upstox_symbol"), table_name="instrument")
    op.drop_column("instrument", "upstox_symbol")
