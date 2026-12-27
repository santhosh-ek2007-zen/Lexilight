"""Book, Chapter, and Lesson ORM models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TimestampMixin, UUIDType, new_uuid, utcnow

if TYPE_CHECKING:
    from app.models.learning import CaseStudy, RecallQuestion
    from app.models.progress import ProcessingJob, ReadingProgress
    from app.models.story import StoryBible, StoryEpisode, StoryLessonLink
    from app.models.user import User


class Book(Base, TimestampMixin):
    """Uploaded PDF book owned by a single user."""

    __tablename__ = "books"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    author: Mapped[str] = mapped_column(String(255), default="Unknown", nullable=False)
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    total_pages: Mapped[int] = mapped_column(Integer, nullable=False)
    empty_pages: Mapped[list[int]] = mapped_column(JSONType, default=list, nullable=False)
    spending_limit_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="uploaded", nullable=False)

    user: Mapped[User] = relationship(back_populates="books")
    chapters: Mapped[list[Chapter]] = relationship(
        back_populates="book",
        cascade="all, delete-orphan",
        order_by="Chapter.chapter_index",
    )
    story_bible: Mapped[StoryBible | None] = relationship(
        back_populates="book",
        cascade="all, delete-orphan",
        uselist=False,
    )
    processing_jobs: Mapped[list[ProcessingJob]] = relationship(
        back_populates="book", cascade="all, delete-orphan"
    )


class Chapter(Base, TimestampMixin):
    """Detected or manually confirmed/edited chapter page span within a Book."""

    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("book_id", "chapter_index", name="uq_chapters_book_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), index=True, nullable=False
    )
    chapter_index: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    start_page: Mapped[int] = mapped_column(Integer, nullable=False)
    end_page: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[str] = mapped_column(String(20), default="high", nullable=False)
    detection_source: Mapped[str] = mapped_column(
        String(30), default="heading_pattern", nullable=False
    )
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="pending", nullable=False)

    book: Mapped[Book] = relationship(back_populates="chapters")
    lessons: Mapped[list[Lesson]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan"
    )
    episodes: Mapped[list[StoryEpisode]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan"
    )
    recall_questions: Mapped[list[RecallQuestion]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan"
    )
    case_studies: Mapped[list[CaseStudy]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan"
    )
    reading_progress: Mapped[list[ReadingProgress]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan"
    )


class Lesson(Base):
    """Extracted and verified/rejected lesson anchored to source pages and quotes."""

    __tablename__ = "lessons"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), index=True, nullable=False
    )
    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("chapters.id", ondelete="CASCADE"), index=True, nullable=False
    )
    lesson_code: Mapped[str] = mapped_column(String(100), nullable=False)
    concept: Mapped[str] = mapped_column(String(500), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_quote: Mapped[str] = mapped_column(Text, nullable=False)
    source_pages: Mapped[list[int]] = mapped_column(JSONType, nullable=False)
    importance: Mapped[str] = mapped_column(String(30), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(30), nullable=False)
    programmatic_evidence: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    semantic_evidence: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    rejection_reasons: Mapped[list[str] | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    chapter: Mapped[Chapter] = relationship(back_populates="lessons")
    story_links: Mapped[list[StoryLessonLink]] = relationship(
        back_populates="lesson", cascade="all, delete-orphan"
    )
