"""Schemas for active recall questions and practical case studies."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RecallQuestion(BaseModel):
    """An active recall question anchored to a verified lesson."""

    question_id: str = Field(..., min_length=1)
    lesson_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=10)
    expected_answer_points: list[str] = Field(..., min_length=1)
    explanation_feedback: str = Field(..., min_length=10)
    difficulty: Literal["foundational", "applied", "synthesis"]


class CaseStudy(BaseModel):
    """A practical real-world scenario applying the chapter's verified lessons."""

    title: str = Field(..., min_length=3)
    scenario: str = Field(..., min_length=40)
    challenge_question: str = Field(..., min_length=10)
    key_principles_to_apply: list[str] = Field(..., min_length=1)
    sample_response_guidance: str = Field(..., min_length=20)
    linked_lesson_ids: list[str] = Field(..., min_length=1)


class LearningPack(BaseModel):
    """Complete learning reinforcement bundle for a chapter."""

    chapter_index: int = Field(..., ge=1)
    recall_questions: list[RecallQuestion] = Field(..., min_length=3, max_length=3)
    case_study: CaseStudy
    expected_learning_outcomes: list[str] = Field(..., min_length=1)
    explanatory_feedback_guidance: str = Field(..., min_length=15)
