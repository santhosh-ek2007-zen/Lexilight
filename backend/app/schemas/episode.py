"""Story episode, verified lesson, and fallback API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.job import ProcessingJobResponse
from app.schemas.learning import LearningPackResponse
from app.schemas.progress import ReadingProgressResponse


class LessonResponse(BaseModel):
    id: uuid.UUID
    lesson_code: str
    concept: str
    explanation: str
    source_quote: str
    source_pages: list[int]
    importance: str
    verification_status: str


class StoryLessonLinkResponse(BaseModel):
    lesson_id: uuid.UUID
    lesson_code: str
    concept: str
    story_passage: str
    how_lesson_is_taught: str
    source_quote: str
    source_pages: list[int]


class StoryEpisodeResponse(BaseModel):
    id: uuid.UUID
    book_id: uuid.UUID
    chapter_id: uuid.UUID
    chapter_index: int
    episode_code: str
    episode_title: str
    narrative_text: str
    episode_summary: str
    status: str
    attempts_used: int
    state_version_after: int | None = None
    lesson_links: list[StoryLessonLinkResponse]
    verified_lessons: list[LessonResponse]
    created_at: datetime


class VerifiedLessonFallbackResponse(BaseModel):
    chapter_id: uuid.UUID
    chapter_index: int
    chapter_title: str
    status: str
    human_review_required: bool
    message: str
    preserved_state_version: int
    failure_reasons: list[str]
    verified_lessons: list[LessonResponse]


class ChapterReaderResponse(BaseModel):
    book_id: uuid.UUID
    book_title: str
    chapter_id: uuid.UUID
    chapter_index: int
    chapter_title: str
    start_page: int
    end_page: int
    chapter_status: str
    episode: StoryEpisodeResponse | None = None
    fallback: VerifiedLessonFallbackResponse | None = None
    verified_lessons: list[LessonResponse]
    learning_pack: LearningPackResponse | None = None
    reading_progress: ReadingProgressResponse | None = None


class ChapterOpenResponse(BaseModel):
    reader: ChapterReaderResponse
    scheduled_jobs: list[ProcessingJobResponse]
    active_job: ProcessingJobResponse | None = None
    lesson_job: ProcessingJobResponse | None = None
