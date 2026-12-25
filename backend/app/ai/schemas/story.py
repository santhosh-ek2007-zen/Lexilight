"""Schemas for Story Bible canon, dynamic state, episodes, and verification."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CharacterProfile(BaseModel):
    """Immutable character identity and personality in the Story Bible canon."""

    character_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    identity: str = Field(..., min_length=5)
    personality: str = Field(..., min_length=5)
    voice_notes: str = Field(..., min_length=3)


class StoryCanon(BaseModel):
    """Fixed canon of the Story Bible; never mutated by episodes."""

    bible_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    setting: str = Field(..., min_length=10)
    world_rules: list[str] = Field(..., min_length=1)
    writing_style: str = Field(..., min_length=5)
    themes: list[str] = Field(default_factory=list)
    characters: list[CharacterProfile] = Field(..., min_length=1)


class DynamicStoryState(BaseModel):
    """Versioned dynamic state updated only after episode validation succeeds."""

    version: int = Field(default=0, ge=0)
    last_validated_episode_id: str | None = None
    last_validated_chapter_index: int | None = None
    events: list[str] = Field(default_factory=list)
    relationships: dict[str, str] = Field(default_factory=dict)
    character_development: dict[str, str] = Field(default_factory=dict)
    conflicts: list[str] = Field(default_factory=list)
    current_plot_position: str = "Opening"
    rolling_summary: str = ""
    previous_episode_summary: str = ""


class EpisodeStateProposal(BaseModel):
    """Proposed dynamic state deltas emitted alongside a generated episode."""

    new_events: list[str] = Field(default_factory=list)
    relationship_updates: dict[str, str] = Field(default_factory=dict)
    character_development_updates: dict[str, str] = Field(default_factory=dict)
    active_conflicts: list[str] = Field(default_factory=list)
    new_plot_position: str = Field(..., min_length=3)
    updated_rolling_summary: str = Field(..., min_length=10)


class EpisodeLessonMapping(BaseModel):
    """Maps a verified lesson to an exact passage inside the generated episode."""

    lesson_id: str = Field(..., min_length=1)
    story_passage: str = Field(..., min_length=15)
    how_lesson_is_taught: str = Field(..., min_length=10)


class StoryEpisode(BaseModel):
    """Structured story episode generated from verified lessons."""

    episode_id: str = Field(..., min_length=1)
    chapter_index: int = Field(..., ge=1)
    episode_title: str = Field(..., min_length=3)
    narrative_text: str = Field(..., min_length=100)
    lesson_mappings: list[EpisodeLessonMapping] = Field(..., min_length=1)
    episode_summary: str = Field(..., min_length=20)
    proposed_state_update: EpisodeStateProposal


class StorySemanticAuditItem(BaseModel):
    """Per-lesson semantic verification result on a generated story episode."""

    lesson_id: str = Field(..., min_length=1)
    meaningfully_taught: bool
    meaning_preserved: bool
    notes: str = Field(..., min_length=3)


class StorySemanticVerificationOutput(BaseModel):
    """Structured AI output for story preservation and continuity verification."""

    lesson_audits: list[StorySemanticAuditItem] = Field(..., min_length=1)
    continuity_passed: bool
    continuity_issues: list[str] = Field(default_factory=list)
    character_consistency_notes: str = Field(..., min_length=3)
    overall_passed: bool
    remediation_feedback: list[str] = Field(default_factory=list)


class StoryCheckReport(BaseModel):
    """Individual story validation check outcome."""

    check_name: str
    passed: bool
    details: list[str] = Field(default_factory=list)


class StoryVerificationResult(BaseModel):
    """Aggregated validation outcome for a single story generation attempt."""

    passed: bool
    checks: list[StoryCheckReport]
    failure_reasons: list[str] = Field(default_factory=list)


class FailedEpisodeFallback(BaseModel):
    """Non-blocking reader fallback when story generation fails all attempts."""

    message: str
    verified_lessons: list[dict]
    preserved_state_version: int
    failure_reasons: list[str]


class EpisodeGenerationOutcome(BaseModel):
    """Final outcome of sequential story generation + retry + validation."""

    status: Literal["validated", "needs_human_review"]
    human_review_required: bool
    attempts_used: int
    episode: StoryEpisode | None = None
    verification_history: list[StoryVerificationResult]
    updated_state: DynamicStoryState
    fallback: FailedEpisodeFallback | None = None
