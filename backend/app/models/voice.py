"""Voice-based Teach-It-Back ORM model."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, UUIDType, new_uuid, utcnow


class VoiceTeachBackAttempt(Base):
    """Persisted transcript, evaluation feedback, and audio retention metadata for a voice teach-back attempt."""

    __tablename__ = "voice_teach_back_attempts"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), index=True, nullable=False
    )
    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("chapters.id", ondelete="CASCADE"), index=True, nullable=False
    )

    # Transcription metadata
    transcript: Mapped[str] = mapped_column(Text, nullable=False)
    detected_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Audio metadata & privacy/retention tracking
    audio_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    audio_mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    audio_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    audio_storage_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    audio_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    audio_retention_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Evaluation & feedback grounded in verified lessons
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    correctly_explained: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    missing_concepts: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    misunderstandings: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    incorrect_interpretations: Mapped[list[str]] = mapped_column(
        JSONType, default=list, nullable=False
    )
    practical_understanding: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggestions_for_improvement: Mapped[list[str]] = mapped_column(
        JSONType, default=list, nullable=False
    )
    recommended_revision: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    evaluation_details: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
