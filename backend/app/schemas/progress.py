"""Reading progress and processing job API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ReadingProgressRequest(BaseModel):
    mode: Literal["story", "fallback_lessons"] = "story"
    scroll_position: float = Field(default=0.0, ge=0.0, le=1.0)
    completed: bool = False


class ReadingProgressResponse(BaseModel):
    id: uuid.UUID
    book_id: uuid.UUID
    chapter_id: uuid.UUID
    mode: str
    scroll_position: float
    completed: bool
    last_read_at: datetime
