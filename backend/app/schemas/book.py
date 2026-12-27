"""Book API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.chapter import ChapterResponse


class BookSummaryResponse(BaseModel):
    id: uuid.UUID
    title: str
    author: str
    original_filename: str
    file_size_bytes: int
    total_pages: int
    empty_pages: list[int]
    status: str
    chapter_count: int
    confirmed_chapters: int
    spending_limit_usd: float
    current_spend_usd: float
    created_at: datetime
    updated_at: datetime


class StoryBibleSummary(BaseModel):
    id: uuid.UUID
    canon_id: str
    title: str
    current_state_version: int
    current_plot_position: str


class BookDetailResponse(BookSummaryResponse):
    chapters: list[ChapterResponse]
    story_bible: StoryBibleSummary | None = None


class BookListResponse(BaseModel):
    books: list[BookSummaryResponse]
