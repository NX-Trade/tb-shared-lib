"""The weekly market recap: one row per week, kept as history."""

from enum import StrEnum

from sqlalchemy import Boolean, Column, Date, DateTime, Float, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from .base import Base


class WeeklyRecapStatusEnum(StrEnum):
    """DRAFT waits for a person; APPROVED waits for ``publish_at``; PUBLISHED no longer changes."""

    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    PUBLISHED = "PUBLISHED"


class WeeklyRecap(Base):
    """What happened in the market in one Monday-to-Friday week.

    ``facts`` holds every figure, computed from stored market data; ``content`` holds the words the
    AI model wrote about them, each story with the news and filings it came from. A week where no
    model gave a usable answer is still stored, ``degraded``, with a numbers-only ``content``.
    Written by tb-research-agent, approved through tb-backend. ``generated_at`` is the version a
    person approves: a rewrite changes it, so an approval of the older text is refused.
    """

    __tablename__ = "weekly_recap"

    id = Column(Integer, primary_key=True, autoincrement=True)
    week_start = Column(Date, nullable=False, unique=True)  # Monday
    week_end = Column(Date, nullable=False)  # Friday
    status = Column(String(12), nullable=False, default="DRAFT", server_default="DRAFT")
    is_backfill = Column(Boolean, nullable=False, default=False, server_default="false")
    degraded = Column(Boolean, nullable=False, default=False, server_default="false")
    error_code = Column(String(64), nullable=True)
    facts = Column(JSONB, nullable=False, default=dict)
    content = Column(JSONB, nullable=False, default=dict)
    hidden_stories = Column(JSONB, nullable=False, default=list, server_default="[]")  # indexes
    model_name = Column(String(100), nullable=True)
    prompt_version = Column(String(16), nullable=True)
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    cost_inr = Column(Float, nullable=True)
    requested_by = Column(Text, nullable=True)  # who asked for a rewrite; None for a scheduled run
    generated_at = Column(DateTime(timezone=True), nullable=False)
    publish_at = Column(DateTime(timezone=True), nullable=False)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    approved_by = Column(Text, nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
