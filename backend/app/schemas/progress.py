"""Reading progress, learning progress, and processing job API schemas."""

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


class ReadingCompletionMetrics(BaseModel):
    """Tracks passive/linear reading completion separately from mastery."""

    chapters_read: int
    total_chapters: int
    completion_rate: float


class DemonstratedUnderstandingMetrics(BaseModel):
    """Tracks active recall, case-study application, and spaced-repetition mastery."""

    lessons_studied: int
    total_verified_lessons: int
    questions_answered: int
    total_questions: int
    questions_correct: int
    average_recall_score: float | None = None
    case_studies_completed: int
    total_case_studies: int
    average_case_score: float | None = None
    reviews_due: int
    reviews_completed: int
    understanding_rate: float


class ChapterProgressBreakdown(BaseModel):
    book_id: uuid.UUID
    chapter_id: uuid.UUID
    chapter_index: int
    chapter_title: str
    reading_completed: bool
    lessons_studied: int
    total_verified_lessons: int
    questions_answered: int
    total_questions: int
    questions_correct: int
    case_study_completed: bool
    reviews_due: int
    reviews_completed: int
    understanding_demonstrated: bool


class LearningProgressResponse(BaseModel):
    """Unified progress dashboard distinguishing reading completion from demonstrated understanding."""

    book_id: uuid.UUID | None = None
    chapters_read: int
    lessons_studied: int
    questions_answered: int
    case_studies_completed: int
    reviews_due: int
    reviews_completed: int
    reading_completion: ReadingCompletionMetrics
    demonstrated_understanding: DemonstratedUnderstandingMetrics
    chapters: list[ChapterProgressBreakdown] = Field(default_factory=list)
