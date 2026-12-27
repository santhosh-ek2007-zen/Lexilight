"""Persistent AIUsageLogs ORM model for cost audit and concurrency-safe budget enforcement."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDType, new_uuid, utcnow

if TYPE_CHECKING:
    from app.models.user import User


class AIUsageLog(Base):
    """Persistent audit log for every AI Gateway invocation."""

    __tablename__ = "ai_usage_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    call_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # SET NULL preserves persistent per-user spending audit even if a book/chapter is deleted.
    book_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="SET NULL"), index=True, nullable=True
    )
    chapter_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("chapters.id", ondelete="SET NULL"), index=True, nullable=True
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model_version: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True, nullable=False
    )
    operation_type: Mapped[str] = mapped_column(String(100), nullable=False)
    validation_result: Mapped[str] = mapped_column(String(50), default="valid", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[User] = relationship(back_populates="ai_usage_logs")
