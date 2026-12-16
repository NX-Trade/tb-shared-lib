"""Instrument Master Model."""

from sqlalchemy import Boolean, Column, Date, DateTime, Integer, SmallInteger, String, text
from sqlalchemy.sql import func

from .base import Base, PostgresUpsertMixin


class Instrument(Base, PostgresUpsertMixin):
    """Master table for trade-able instruments/stocks."""

    __tablename__ = "instrument"

    instrument_id = Column(Integer, primary_key=True, autoincrement=True)
    isin = Column(String(50), unique=True, nullable=False, index=True)
    symbol = Column(String(100), nullable=False, index=True)
    upstox_symbol = Column(String(50), nullable=True, index=True)
    # Angel One's own instrument identifier (``symboltoken`` from their scrip
    # master); nullable because it's populated by a separate tb-collector sync
    # job, not known at instrument creation time.
    angelone_symbol = Column(String(20), nullable=True, index=True)
    # ICICI Direct (Breeze) ``stock_code`` from their security master, e.g. RELIND
    # for RELIANCE. Populated by a tb-collector sync job, like ``angelone_symbol``.
    icici_stock_code = Column(String(20), nullable=True, index=True)
    company_name = Column(String(500))
    sector = Column(String(200))
    is_fno = Column(SmallInteger, default=0)
    is_index = Column(SmallInteger, default=0)
    is_nifty_50 = Column(SmallInteger, default=0)
    is_nifty_next50 = Column(SmallInteger, default=0)
    is_nifty_100 = Column(SmallInteger, default=0)
    is_nifty_500 = Column(SmallInteger, default=0)
    is_mid_cap = Column(SmallInteger, default=0)
    is_small_cap = Column(SmallInteger, default=0)
    # The column is NOT NULL DEFAULT 0 in Postgres. Declaring it nullable with
    # no default meant SQLAlchemy sent an explicit NULL for any Instrument built
    # without one, overriding the server default and failing the constraint —
    # scripts/4_load_historical_index_data.py hit this creating a new index row.
    lot_size = Column(Integer, nullable=False, default=0, server_default="0")
    # Still listed on NSE (16 Dec 2026). tb-collector's instrument sync sets it false, with ``delisted_on``, when a
    # stock leaves the Upstox equity list (a merger, a delisting), and true again if it comes back. The row and its
    # price history stay, so backtests keep stocks that later delisted; anything that picks stocks to fetch or
    # trade filters on it.
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true"), index=True
    )
    delisted_on = Column(Date, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def __repr__(self):
        return (
            f"<Instrument(id={self.instrument_id}, "
            f"symbol={self.symbol}, "
            f"upstox_symbol={self.upstox_symbol}, "
            f"isin={self.isin}, "
            f"is_index={self.is_index})>"
        )
