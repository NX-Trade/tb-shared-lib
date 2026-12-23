"""One row per attempt to get an answer from an AI model (tb_utils.ai)."""

from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
)
from sqlalchemy.sql import func

from .base import Base


class AiCallStatusEnum(StrEnum):
    """How an attempt ended. SKIPPED: the provider's breaker was open, so nothing was sent."""

    OK = "OK"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class AiCall(Base):
    """What was asked for, which model answered, and what it cost.

    The full request and response are in ``external_api_request``: found by ``correlation_id``, or
    by ``request_id`` on rows copied from before this table existed. Kept indefinitely, like the
    HTTP rows of AI providers. ``call_id`` groups the attempts of one question.
    """

    __tablename__ = "ai_call"

    ai_call_id = Column(BigInteger, primary_key=True, autoincrement=True)
    call_id = Column(String(36), nullable=False, index=True)
    attempt = Column(SmallInteger, nullable=False, default=1)
    purpose = Column(String(32), nullable=False)  # AiPurposeEnum, or UNKNOWN on copied rows
    provider = Column(String(16), nullable=False)
    model = Column(String(100), nullable=False)
    symbol = Column(String(30))
    signal_id = Column(
        Integer, ForeignKey("trading_signal.signal_id", ondelete="SET NULL"), index=True
    )
    reference = Column(String(64))  # e.g. a filing's sequence id
    status = Column(String(10), nullable=False)
    error_code = Column(String(50))
    error_message = Column(String(500))
    http_status = Column(Integer)
    prompt_tokens = Column(Integer)
    completion_tokens = Column(Integer)
    thought_tokens = Column(Integer)
    cost_inr = Column(Numeric(10, 4))
    latency_ms = Column(Integer)
    is_fallback = Column(Boolean, nullable=False, default=False, server_default="false")
    correlation_id = Column(String(36), index=True)
    request_id = Column(BigInteger)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("ix_ai_call_created_at", "created_at"),
        Index("ix_ai_call_purpose_created_at", "purpose", "created_at"),
    )

    def __repr__(self):
        return f"<AiCall(id={self.ai_call_id}, {self.purpose}, {self.model}, {self.status})>"
