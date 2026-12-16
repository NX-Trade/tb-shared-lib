"""Scheduled market events that move the whole market: RBI policy, FOMC, the Union Budget, elections.

Filled from ``tb_utils/market_events.json`` (a curated, source-checked list) by tb-collector's
``sync_market_events``; company results stay in ``corporate_event``. ``india_session`` is the first NSE session that
can react: a decision after 15:30 IST (FOMC, at night in India) or on a closed day counts on the next session.
"""

from sqlalchemy import BigInteger, Column, Date, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from .base import Base, PostgresUpsertMixin


class MarketEvent(Base, PostgresUpsertMixin):
    __tablename__ = "market_event"
    __table_args__ = (
        UniqueConstraint(
            "event_type", "event_date", "title", name="uq_market_event_type_date_title"
        ),
        Index("ix_market_event_india_session", "india_session"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    event_type = Column(
        String(32), nullable=False
    )  # RBI_POLICY | FOMC | UNION_BUDGET | ELECTION_RESULT | ...
    country = Column(String(2), nullable=False)  # IN | US
    event_date = Column(Date, nullable=False)  # the date where it happens (local)
    event_at = Column(DateTime(timezone=True), nullable=True)  # announcement moment, when known
    india_session = Column(Date, nullable=False)  # first NSE session that can react
    title = Column(String(200), nullable=False)
    importance = Column(String(8), nullable=False)  # HIGH | MEDIUM | LOW
    status = Column(String(12), nullable=False)  # CONFIRMED | TENTATIVE
    source = Column(String(300), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
