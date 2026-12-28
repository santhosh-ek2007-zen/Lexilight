"""Chapter detection, confirmation, and episode generation request schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ChapterResponse(BaseModel):
    id: uuid.UUID
    book_id: uuid.UUID
    chapter_index: int
    title: str
    start_page: int
    end_page: int
    confidence: str
    detection_source: str
    confirmed: bool
    status: str
    has_validated_episode: bool = False
    has_fallback: bool = False
    updated_at: datetime


class ChapterBoundaryEditItem(BaseModel):
    action: Literal["update", "add", "remove"]
    chapter_index: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=500)
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)


class ConfirmChaptersRequest(BaseModel):
    edits: list[ChapterBoundaryEditItem] = Field(default_factory=list)
    confirm_all: bool = True


class GenerateEpisodeRequest(BaseModel):
    auto_confirm_if_needed: bool = False
    idempotency_key: str | None = None


class OpenChapterRequest(BaseModel):
    auto_confirm_if_needed: bool = False
    force_regenerate: bool = False
    idempotency_key: str | None = None
