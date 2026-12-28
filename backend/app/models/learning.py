"""Learning & spaced-repetition ORM models: RecallQuestions, RecallAttempts, CaseStudies, CaseResponses, ReviewSchedules, ReviewHistory."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TimestampMixin, UUIDType, new_uuid, utcnow

if TYPE_CHECKING:
    from app.models.book import Chapter


class RecallQuestion(Base):
    """Active recall question anchored to a chapter and verified lesson."""

    __tablename__ = "recall_questions"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), index=True, nullable=False
    )
    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("chapters.id", ondelete="CASCADE"), index=True, nullable=False
    )
    lesson_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True
    )
    question_code: Mapped[str] = mapped_column(String(100), nullable=False)
    question_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    expected_answer_points: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    explanation_feedback: Mapped[str] = mapped_column(Text, nullable=False)
    difficulty: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    chapter: Mapped[Chapter] = relationship(back_populates="recall_questions")
    attempts: Mapped[list[RecallAttempt]] = relationship(
        back_populates="recall_question", cascade="all, delete-orphan"
    )


class RecallAttempt(Base):
    """User answer attempt for an active recall question."""

    __tablename__ = "recall_attempts"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    recall_question_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("recall_questions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_answer: Mapped[str] = mapped_column(Text, nullable=False)
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluation_details: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    recall_question: Mapped[RecallQuestion] = relationship(back_populates="attempts")


class CaseStudy(Base):
    """Practical real-world case study generated for a chapter."""

    __tablename__ = "case_studies"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    book_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("books.id", ondelete="CASCADE"), index=True, nullable=False
    )
    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("chapters.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    scenario: Mapped[str] = mapped_column(Text, nullable=False)
    challenge_question: Mapped[str] = mapped_column(Text, nullable=False)
    key_principles_to_apply: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    sample_response_guidance: Mapped[str] = mapped_column(Text, nullable=False)
    linked_lesson_codes: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    expected_learning_outcomes: Mapped[list[str]] = mapped_column(
        JSONType, default=list, nullable=False
    )
    explanatory_feedback_guidance: Mapped[str] = mapped_column(
        Text, default="", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    chapter: Mapped[Chapter] = relationship(back_populates="case_studies")
    responses: Mapped[list[CaseResponse]] = relationship(
        back_populates="case_study", cascade="all, delete-orphan"
    )


class CaseResponse(Base):
    """User response submitted to a practical case study."""

    __tablename__ = "case_responses"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    case_study_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("case_studies.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_response: Mapped[str] = mapped_column(Text, nullable=False)
    ai_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    evaluation_details: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    case_study: Mapped[CaseStudy] = relationship(back_populates="responses")


class ReviewSchedule(Base, TimestampMixin):
    """Spaced-repetition review schedule for a user's chapter or lesson."""

    __tablename__ = "review_schedules"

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
    lesson_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True
    )
    next_review_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    interval_days: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    ease_factor: Mapped[float] = mapped_column(Float, default=2.5, nullable=False)
    repetitions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="scheduled", nullable=False)
    pending_situation: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    history: Mapped[list[ReviewHistory]] = relationship(
        back_populates="schedule", cascade="all, delete-orphan"
    )


class ReviewHistory(Base):
    """Historical log of completed spaced-repetition reviews."""

    __tablename__ = "review_history"

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=new_uuid)
    review_schedule_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("review_schedules.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    situation_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    situation_scenario: Mapped[str | None] = mapped_column(Text, nullable=True)
    challenge_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    interval_days_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    schedule: Mapped[ReviewSchedule] = relationship(back_populates="history")
