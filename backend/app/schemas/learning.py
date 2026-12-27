"""Learning pack (active recall questions & case study) API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class RecallQuestionResponse(BaseModel):
    id: uuid.UUID
    question_code: str
    lesson_id: uuid.UUID | None = None
    question: str
    expected_answer_points: list[str]
    explanation_feedback: str
    difficulty: str


class CaseStudyResponse(BaseModel):
    id: uuid.UUID
    title: str
    scenario: str
    challenge_question: str
    key_principles_to_apply: list[str]
    sample_response_guidance: str
    linked_lesson_codes: list[str]
    expected_learning_outcomes: list[str]
    explanatory_feedback_guidance: str


class LearningPackResponse(BaseModel):
    chapter_id: uuid.UUID
    chapter_index: int
    recall_questions: list[RecallQuestionResponse]
    case_study: CaseStudyResponse | None = None


class RecallAttemptRequest(BaseModel):
    user_answer: str = Field(..., min_length=1)


class RecallAttemptResponse(BaseModel):
    id: uuid.UUID
    recall_question_id: uuid.UUID
    user_answer: str
    feedback: str | None = None
    created_at: datetime


class CaseResponseRequest(BaseModel):
    user_response: str = Field(..., min_length=1)


class CaseResponseItem(BaseModel):
    id: uuid.UUID
    case_study_id: uuid.UUID
    user_response: str
    ai_feedback: str | None = None
    created_at: datetime
