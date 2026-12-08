"""Compress futures_intraday chunks older than 30 days.

The 1-minute-candle backfill (scripts/backfill_futures_intraday.py) writes about 80,000 rows per
underlying from Oct 2024, roughly 7 GB uncompressed for the F&O universe on a disk with 16 GB free;
the live task adds about 14 MB a day. Compressed by symbol, ordered by time, as intraday_candle is.
Old rows are read by symbol and time range (backtests), which is what this layout serves.

Revision ID: b2c3d4e5f6a7
Revises: f7a1c2d3e4b5
"""

from alembic import op

revision = "b2c3d4e5f6a7"
down_revision = "f7a1c2d3e4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE futures_intraday SET (
            timescaledb.compress,
            timescaledb.compress_segmentby = 'symbol',
            timescaledb.compress_orderby = 'ts DESC, expiry_date'
        )
        """
    )
    op.execute("SELECT add_compression_policy('futures_intraday', INTERVAL '30 days')")


def downgrade() -> None:
    op.execute("SELECT remove_compression_policy('futures_intraday', if_exists => TRUE)")
    op.execute(
        """
        DO $$
        DECLARE chunk regclass;
        BEGIN
            FOR chunk IN SELECT show_chunks('futures_intraday') LOOP
                PERFORM decompress_chunk(chunk, if_compressed => TRUE);
            END LOOP;
        END $$
        """
    )
    op.execute("ALTER TABLE futures_intraday SET (timescaledb.compress = FALSE)")
