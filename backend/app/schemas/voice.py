"""API response schemas for Phase 7 Voice-Based Teach-It-Back."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class VoiceTeachBackResponse(BaseModel):
    """Response payload for a voice teach-it-back evaluation and its history record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    book_id: uuid.UUID
    chapter_id: uuid.UUID
    transcript: str
    detected_language: str | None = None
    duration_seconds: float | None = None
    audio_mime_type: str | None = None
    audio_size_bytes: int | None = None
    audio_retained: bool = False
    audio_deleted_at: datetime | None = None
    audio_retention_expires_at: datetime | None = None
    score: float | None = None
    overall_summary: str | None = None
    correctly_explained: list[str] = []
    missing_concepts: list[str] = []
    misunderstandings: list[str] = []
    incorrect_interpretations: list[str] = []
    practical_understanding: str | None = None
    suggestions_for_improvement: list[str] = []
    recommended_revision: list[str] = []
    created_at: datetime
