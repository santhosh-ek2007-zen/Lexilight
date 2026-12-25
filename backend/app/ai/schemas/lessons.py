"""Schemas for lesson extraction and two-level lesson verification."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ExtractedLesson(BaseModel):
    """A single lesson extracted from a book chapter with source evidence."""

    lesson_id: str = Field(..., min_length=1)
    concept: str = Field(..., min_length=3)
    explanation: str = Field(..., min_length=10)
    source_quote: str = Field(..., min_length=10)
    source_pages: list[int] = Field(..., min_length=1)
    importance: Literal["core", "supporting", "illustrative"]

    @field_validator("source_pages")
    @classmethod
    def validate_positive_pages(cls, pages: list[int]) -> list[int]:
        if any(p < 1 for p in pages):
            raise ValueError("source_pages must contain 1-indexed positive page numbers.")
        return sorted(set(pages))


class LessonExtractionOutput(BaseModel):
    """Structured AI output for chapter lesson extraction."""

    chapter_title: str = Field(..., min_length=1)
    lessons: list[ExtractedLesson] = Field(..., min_length=1)


class SemanticVerificationItem(BaseModel):
    """AI semantic audit verdict for one programmatically verified lesson."""

    lesson_id: str = Field(..., min_length=1)
    supported: bool
    meaning_preserved: bool
    approved: bool
    distortion_notes: str = ""
    rationale: str = Field(..., min_length=5)
    evidence_excerpt: str = Field(..., min_length=5)


class SemanticVerificationOutput(BaseModel):
    """Structured AI output for semantic lesson verification."""

    verifications: list[SemanticVerificationItem] = Field(..., min_length=1)


class ProgrammaticVerificationDetail(BaseModel):
    """Deterministic quote and page verification result for a lesson."""

    lesson_id: str
    quote_found: bool
    pages_valid: bool
    matched_pages: list[int] = Field(default_factory=list)
    invalid_pages: list[int] = Field(default_factory=list)
    failure_reason: str | None = None


class VerifiedLesson(BaseModel):
    """A lesson that passed both programmatic and semantic verification."""

    lesson_id: str
    concept: str
    explanation: str
    source_quote: str
    source_pages: list[int]
    importance: Literal["core", "supporting", "illustrative"]
    programmatic_evidence: ProgrammaticVerificationDetail
    semantic_evidence: SemanticVerificationItem


class RejectedLesson(BaseModel):
    """A lesson rejected during programmatic or semantic verification."""

    lesson: ExtractedLesson
    stage: Literal["programmatic", "semantic"]
    reasons: list[str]
    programmatic_detail: ProgrammaticVerificationDetail
    semantic_detail: SemanticVerificationItem | None = None


class LessonVerificationResult(BaseModel):
    """Full lesson verification report for a chapter."""

    chapter_index: int
    chapter_title: str
    verified_lessons: list[VerifiedLesson]
    rejected_lessons: list[RejectedLesson]
    all_passed: bool
