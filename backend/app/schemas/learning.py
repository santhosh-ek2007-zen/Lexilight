"""Learning pack, contextual vocabulary, evaluation, and spaced repetition API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class RecallQuestionResponse(BaseModel):
    id: uuid.UUID
    question_code: str
    question_type: str | None = None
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
    is_correct: bool | None = None
    score: float | None = None
    feedback: str | None = None
    strengths: list[str] = Field(default_factory=list)
    missing_points: list[str] = Field(default_factory=list)
    created_at: datetime


class CaseResponseRequest(BaseModel):
    user_response: str = Field(..., min_length=1)


class CaseResponseItem(BaseModel):
    id: uuid.UUID
    case_study_id: uuid.UUID
    user_response: str
    ai_feedback: str | None = None
    score: float | None = None
    principles_applied: list[str] = Field(default_factory=list)
    missed_principles: list[str] = Field(default_factory=list)
    created_at: datetime


class VocabularyLookupRequest(BaseModel):
    word: str = Field(..., min_length=1, max_length=120)
    paragraph: str = Field(..., min_length=1)
    word_position: int = Field(..., ge=0)


class VocabularyLookupResponse(BaseModel):
    word: str
    normalized_word: str
    word_position: int
    part_of_speech: str
    concise_definition: str
    contextual_explanation: str
    model_version: str
    prompt_version: str
    cache_hit: bool
    cache_key: str


class ReviewSituationResponse(BaseModel):
    schedule_id: uuid.UUID
    chapter_id: uuid.UUID
    chapter_title: str
    repetition_number: int
    interval_days: int
    title: str
    scenario: str
    challenge_question: str
    key_principles_to_apply: list[str]
    linked_lesson_codes: list[str]


class ReviewSubmitRequest(BaseModel):
    user_response: str = Field(..., min_length=1)
    rating: int | None = Field(default=None, ge=1, le=5)


class ReviewHistoryItem(BaseModel):
    id: uuid.UUID
    review_schedule_id: uuid.UUID
    rating: int
    notes: str | None = None
    situation_title: str | None = None
    situation_scenario: str | None = None
    challenge_question: str | None = None
    user_response: str | None = None
    ai_feedback: str | None = None
    score: float | None = None
    interval_days_after: int | None = None
    reviewed_at: datetime


class ReviewScheduleResponse(BaseModel):
    id: uuid.UUID
    book_id: uuid.UUID
    chapter_id: uuid.UUID
    chapter_index: int | None = None
    chapter_title: str | None = None
    lesson_id: uuid.UUID | None = None
    next_review_at: datetime
    interval_days: int
    ease_factor: float
    repetitions: int
    status: str
    is_due: bool
    has_pending_situation: bool = False
    history: list[ReviewHistoryItem] = Field(default_factory=list)


class ReviewSubmitResponse(BaseModel):
    schedule: ReviewScheduleResponse
    history_entry: ReviewHistoryItem
    principles_applied: list[str] = Field(default_factory=list)
    missed_principles: list[str] = Field(default_factory=list)
