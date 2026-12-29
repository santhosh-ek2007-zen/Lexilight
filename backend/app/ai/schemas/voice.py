"""AI evaluation schema for voice-based Teach-It-Back."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TeachBackEvaluation(BaseModel):
    """Structured evaluation of a spoken explanation against verified chapter lessons."""

    score: float = Field(..., ge=0.0, le=1.0)
    overall_summary: str = Field(..., min_length=10)
    correctly_explained: list[str] = Field(default_factory=list)
    missing_concepts: list[str] = Field(default_factory=list)
    misunderstandings: list[str] = Field(default_factory=list)
    incorrect_interpretations: list[str] = Field(default_factory=list)
    practical_understanding: str = Field(..., min_length=5)
    suggestions_for_improvement: list[str] = Field(default_factory=list)
    recommended_revision: list[str] = Field(default_factory=list)
