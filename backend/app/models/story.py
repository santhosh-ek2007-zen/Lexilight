"""StoryBible, StoryState, StoryEpisode, and StoryLessonLink ORM models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TimestampMixin, UUIDType, new_uuid, utcnow

if TYPE_CHECKING:
    from app.models.book import Book, Chapter, Lesson


class StoryBible(Base, TimestampMixin):
    """Immutable fixed Story Canon scoped to a Book."""

    __tablename__ = "story_bibles"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    canon_id: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    canon_data: Mapped[dict] = mapped_column(JSONType, nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    book: Mapped[Book] = relationship(back_populates="story_bible")
    states: Mapped[list[StoryState]] = relationship(
        back_populates="story_bible",
        cascade="all, delete-orphan",
        order_by="StoryState.version",
    )
    episodes: Mapped[list[StoryEpisode]] = relationship(
        back_populates="story_bible", cascade="all, delete-orphan"
    )


class StoryState(Base):
    """Versioned Dynamic Story State updated ONLY after validated episodes."""

    __tablename__ = "story_states"
    __table_args__ = (
        UniqueConstraint("story_bible_id", "version", name="uq_story_states_bible_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    story_bible_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("story_bibles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    last_validated_episode_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("story_episodes.id", ondelete="SET NULL"), nullable=True
    )
    last_validated_chapter_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state_data: Mapped[dict] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    story_bible: Mapped[StoryBible] = relationship(back_populates="states")


class StoryEpisode(Base, TimestampMixin):
    """Generated episode outcome (validated story or needs_human_review fallback)."""

    __tablename__ = "story_episodes"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), index=True, nullable=False
    )
    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("chapters.id", ondelete="CASCADE"), index=True, nullable=False
    )
    story_bible_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("story_bibles.id", ondelete="CASCADE"), nullable=False
    )
    episode_code: Mapped[str] = mapped_column(String(100), nullable=False)
    chapter_index: Mapped[int] = mapped_column(Integer, nullable=False)
    episode_title: Mapped[str] = mapped_column(String(500), nullable=False)
    narrative_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    episode_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    human_review_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    attempts_used: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    verification_history: Mapped[list[dict]] = mapped_column(JSONType, default=list, nullable=False)
    proposed_state_update: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    state_version_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fallback_data: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    chapter: Mapped[Chapter] = relationship(back_populates="episodes")
    story_bible: Mapped[StoryBible] = relationship(back_populates="episodes")
    lesson_links: Mapped[list[StoryLessonLink]] = relationship(
        back_populates="episode", cascade="all, delete-orphan"
    )


class StoryLessonLink(Base):
    """Links a verified lesson to the exact passage teaching it inside a StoryEpisode."""

    __tablename__ = "story_lesson_links"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    story_episode_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("story_episodes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    lesson_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("lessons.id", ondelete="CASCADE"), index=True, nullable=False
    )
    story_passage: Mapped[str] = mapped_column(Text, nullable=False)
    how_lesson_is_taught: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    episode: Mapped[StoryEpisode] = relationship(back_populates="lesson_links")
    lesson: Mapped[Lesson] = relationship(back_populates="story_links")
