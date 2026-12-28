"""Schemas for active recall questions and practical case studies."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


_DIFFICULTY_TO_QUESTION_TYPE = {
    "foundational": "conceptual",
    "applied": "application",
    "synthesis": "reflection",
}


class RecallQuestion(BaseModel):
    """An active recall question anchored to a verified lesson."""

    question_id: str = Field(..., min_length=1)
    lesson_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=10)
    expected_answer_points: list[str] = Field(..., min_length=1)
    explanation_feedback: str = Field(..., min_length=10)
    difficulty: Literal["foundational", "applied", "synthesis"]
    question_type: Literal["conceptual", "application", "reflection"] | None = None

    @model_validator(mode="after")
    def _default_question_type(self) -> RecallQuestion:
        if self.question_type is None:
            self.question_type = _DIFFICULTY_TO_QUESTION_TYPE[self.difficulty]
        return self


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


class ContextualVocabularyMeaning(BaseModel):
    """Contextual definition and explanation for a selected word in a paragraph."""

    word: str = Field(..., min_length=1)
    part_of_speech: str = Field(default="term", min_length=1)
    concise_definition: str = Field(..., min_length=5)
    contextual_explanation: str = Field(..., min_length=10)


class RecallEvaluation(BaseModel):
    """Structured evaluation of a user's active recall answer against verified lessons."""

    is_correct: bool
    score: float = Field(..., ge=0.0, le=1.0)
    feedback: str = Field(..., min_length=10)
    strengths: list[str] = Field(default_factory=list)
    missing_points: list[str] = Field(default_factory=list)


class CaseStudyEvaluation(BaseModel):
    """Explanatory feedback for a user's practical case study decision."""

    score: float = Field(..., ge=0.0, le=1.0)
    explanatory_feedback: str = Field(..., min_length=20)
    principles_applied: list[str] = Field(default_factory=list)
    missed_principles: list[str] = Field(default_factory=list)


class ReviewSituation(BaseModel):
    """Fresh practical situation generated for a spaced-repetition review."""

    title: str = Field(..., min_length=3)
    scenario: str = Field(..., min_length=40)
    challenge_question: str = Field(..., min_length=10)
    key_principles_to_apply: list[str] = Field(..., min_length=1)
    sample_response_guidance: str = Field(..., min_length=20)
    linked_lesson_ids: list[str] = Field(..., min_length=1)


class ReviewEvaluation(BaseModel):
    """Structured evaluation of a user's spaced-repetition review response."""

    score: float = Field(..., ge=0.0, le=1.0)
    recommended_rating: int = Field(..., ge=1, le=5)
    explanatory_feedback: str = Field(..., min_length=20)
    principles_applied: list[str] = Field(default_factory=list)
    missed_principles: list[str] = Field(default_factory=list)
