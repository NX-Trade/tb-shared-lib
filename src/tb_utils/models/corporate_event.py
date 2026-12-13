"""Corporate Event and Trading Holiday Models."""

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ENUM, JSONB
from sqlalchemy.sql import func

from .base import Base, PostgresUpsertMixin


class CorporateEvent(Base, PostgresUpsertMixin):
    """Corporate events table for tracking company actions."""

    __tablename__ = "corporate_event"

    event_id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(20), nullable=False, index=True)
    company_name = Column(String(200))

    event_type = Column(
        ENUM(
            "RESULT",
            "DIVIDEND",
            "AGM",
            "BONUS",
            "SPLIT",
            "BUYBACK",
            "RIGHTS",
            "OTHER",
            name="event_type",
            create_type=False,
        ),
        nullable=False,
        index=True,
    )

    event_date = Column(DateTime(timezone=True), nullable=False, index=True)
    ex_date = Column(DateTime(timezone=True))
    record_date = Column(DateTime(timezone=True))
    purpose = Column(String(50))
    description = Column(Text)
    isin = Column(String(20))

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("symbol", "event_date", name="uix_corporate_event_key"),)

    def __repr__(self):
        return (
            f"<CorporateEvent(symbol={self.symbol}, "
            f"type={self.event_type}, "
            f"date={self.event_date})>"
        )


class TradingHoliday(Base):
    """Trading holidays table for NSE calendar."""

    __tablename__ = "trading_holiday"

    holiday_id = Column(Integer, primary_key=True, autoincrement=True)
    holiday_date = Column(DateTime(timezone=True), nullable=False, unique=True, index=True)
    holiday_name = Column(String(200), nullable=False)
    holiday_type = Column(String(50), default="TRADING")
    week_day = Column(String(20))
    created_at = Column(DateTime(timezone=True), default=func.now())

    def __repr__(self):
        return f"<TradingHoliday(date={self.holiday_date}, name={self.holiday_name})>"


class CorporateAnnouncement(Base, PostgresUpsertMixin):
    """Corporate announcements table for tracking NSE filings."""

    __tablename__ = "corporate_announcement"

    id = Column(Integer, primary_key=True, autoincrement=True)
    seq_id = Column(String(50), nullable=False, unique=True, index=True)
    symbol = Column(String(20), nullable=False, index=True)
    company_name = Column(String(200))
    industry = Column(String(200))
    category = Column(String(200))
    subject = Column(Text)
    announcement_text = Column(Text)
    announcement_date = Column(DateTime(timezone=True), nullable=False, index=True)
    attachment_url = Column(String(500))
    isin = Column(String(20))

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("seq_id", name="uq_corporate_announcement_seq_id"),)

    def __repr__(self):
        return (
            f"<CorporateAnnouncement(symbol={self.symbol}, "
            f"seq_id={self.seq_id}, "
            f"date={self.announcement_date})>"
        )


class AnnouncementInsight(Base):
    """What Gemini read in one announcement's PDF: structured facts, one row per announcement.

    Created by tb-collector (``fetch_announcement_documents``: PDF downloaded through nselib's NSE
    session, text extracted, status PENDING), then filled by tb-research-agent
    (``tasks/announcement_insights.py``). ``data`` is the whole validated
    answer (``tb_utils.announcements.INSIGHT_SCHEMA``); the columns beside it are the parts that are
    filtered or sorted on. Numbers the model gave that do not appear in the PDF text are dropped and
    listed in ``data["ungrounded"]``. A row that could not be read (no PDF, a scanned PDF,
    Gemini down) is kept with its ``status`` so it is not retried forever.
    """

    __tablename__ = "announcement_insight"

    id = Column(Integer, primary_key=True, autoincrement=True)
    seq_id = Column(String(50), nullable=False, unique=True)  # corporate_announcement.seq_id
    symbol = Column(String(20), nullable=False, index=True)
    announcement_date = Column(DateTime(timezone=True), nullable=False, index=True)
    category = Column(String(200), nullable=True)
    # PENDING | OK | NO_PDF | NO_TEXT | INVALID | LLM_ERROR | TOO_OLD (over 30 days old, never read)
    status = Column(String(16), nullable=False)
    event_type = Column(String(32), nullable=True, index=True)
    direction = Column(String(10), nullable=True)  # POSITIVE | NEGATIVE | NEUTRAL
    materiality = Column(String(8), nullable=True)  # HIGH | MEDIUM | LOW
    headline = Column(Text, nullable=True)
    order_value_cr = Column(Numeric(16, 2), nullable=True)
    data = Column(JSONB, nullable=False, default=dict)
    pdf_chars = Column(Integer, nullable=True)
    pdf_text = Column(
        Text, nullable=True
    )  # extracted by tb-collector (first MAX_PDF_CHARS), read by the model
    model_name = Column(String(64), nullable=True)
    prompt_version = Column(String(16), nullable=True)
    correlation_id = Column(String(64), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
