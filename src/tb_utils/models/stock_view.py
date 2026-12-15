"""A stock's view (``tb_utils.stock_view``) as it was shown: kept as history, never rewritten.

DAILY: one row per stock per trading day, stamped at that day's 15:30 IST close and built after
the evening data is in. INTRADAY: an F&O stock's row is written only when its view changed
(``signature``), plus the day's last run; the latest intraday view is served from Redis.
"""

from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from .base import Base, PostgresUpsertMixin


class StockView(Base, PostgresUpsertMixin):
    __tablename__ = "stock_view"
    __table_args__ = (
        UniqueConstraint("symbol", "kind", "as_of", name="uq_stock_view_symbol_kind_as_of"),
        Index("ix_stock_view_day_kind_setup", "trade_date", "kind", "setup"),
        Index("ix_stock_view_symbol_as_of", "symbol", "as_of"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    symbol = Column(String(50), nullable=False)
    kind = Column(String(10), nullable=False)  # DAILY | INTRADAY
    trade_date = Column(Date, nullable=False)
    as_of = Column(DateTime(timezone=True), nullable=False)  # the data's moment
    version = Column(Integer, nullable=False)  # tb_utils.stock_view.VIEW_VERSION
    setup = Column(String(30), nullable=False)
    direction = Column(String(4), nullable=False)  # UP | DOWN
    level = Column(Numeric(12, 2), nullable=False)
    price = Column(Numeric(12, 2), nullable=False)
    signs_for = Column(SmallInteger, nullable=False)
    signs_against = Column(SmallInteger, nullable=False)
    confirm_met = Column(SmallInteger, nullable=False)
    confirm_total = Column(SmallInteger, nullable=False)
    signature = Column(String(64), nullable=False)  # what changed means: see view_signature
    view = Column(JSONB, nullable=False)  # the whole view, rendered text included
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
