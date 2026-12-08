"""add futures_intraday: stock and index futures every 5 minutes (price, volume, OI)

A new, empty table, made a TimescaleDB hypertable on ``ts`` (7-day chunks) like
``option_chain``; with no rows to migrate this is instant and safe in session.
Compression is not configured: backfills write past rows.

Revision ID: f7a1c2d3e4b5
Revises: 5ad260bdf049
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "f7a1c2d3e4b5"
down_revision = "5ad260bdf049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "futures_intraday",
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("symbol", sa.String(30), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("instrument_key", sa.String(40)),
        sa.Column("open", sa.Numeric(14, 4)),
        sa.Column("high", sa.Numeric(14, 4)),
        sa.Column("low", sa.Numeric(14, 4)),
        sa.Column("ltp", sa.Numeric(14, 4)),
        sa.Column("average_price", sa.Numeric(14, 4)),
        sa.Column("volume", sa.BigInteger()),
        sa.Column("open_interest", sa.BigInteger()),
        sa.Column("oi_day_high", sa.BigInteger()),
        sa.Column("oi_day_low", sa.BigInteger()),
        sa.Column("change_in_oi", sa.BigInteger()),
        sa.Column("bid_price", sa.Numeric(14, 4)),
        sa.Column("ask_price", sa.Numeric(14, 4)),
        sa.Column("bid_qty", sa.Integer()),
        sa.Column("ask_qty", sa.Integer()),
        sa.Column("total_buy_qty", sa.BigInteger()),
        sa.Column("total_sell_qty", sa.BigInteger()),
        sa.Column("underlying_value", sa.Numeric(14, 4)),
        sa.Column("lot_size", sa.Integer()),
        sa.Column("source", sa.String(16), nullable=False, server_default="UPSTOX"),
        sa.PrimaryKeyConstraint("ts", "symbol", "expiry_date", name="futures_intraday_pkey"),
    )
    op.create_index(
        "ix_futures_intraday_symbol_ts", "futures_intraday", ["symbol", sa.text("ts DESC")]
    )
    op.execute(
        """
        SELECT create_hypertable(
            'futures_intraday', 'ts',
            chunk_time_interval => INTERVAL '7 days',
            if_not_exists => TRUE
        )
        """
    )


def downgrade() -> None:
    op.drop_table("futures_intraday")
