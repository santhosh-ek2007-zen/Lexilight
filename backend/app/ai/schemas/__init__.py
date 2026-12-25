"""Structured Pydantic schemas for LexiLight AI operations."""

from app.ai.schemas.learning import CaseStudy, LearningPack, RecallQuestion
from app.ai.schemas.lessons import (
    ExtractedLesson,
    LessonExtractionOutput,
    LessonVerificationResult,
    ProgrammaticVerificationDetail,
    RejectedLesson,
    SemanticVerificationItem,
    SemanticVerificationOutput,
    VerifiedLesson,
)
from app.ai.schemas.story import (
    CharacterProfile,
    DynamicStoryState,
    EpisodeGenerationOutcome,
    EpisodeLessonMapping,
    EpisodeStateProposal,
    FailedEpisodeFallback,
    StoryCanon,
    StoryCheckReport,
    StoryEpisode,
    StorySemanticAuditItem,
    StorySemanticVerificationOutput,
    StoryVerificationResult,
)

__all__ = [
    "CaseStudy",
    "CharacterProfile",
    "DynamicStoryState",
    "EpisodeGenerationOutcome",
    "EpisodeLessonMapping",
    "EpisodeStateProposal",
    "ExtractedLesson",
    "FailedEpisodeFallback",
    "LearningPack",
    "LessonExtractionOutput",
    "LessonVerificationResult",
    "ProgrammaticVerificationDetail",
    "RecallQuestion",
    "RejectedLesson",
    "SemanticVerificationItem",
    "SemanticVerificationOutput",
    "StoryCanon",
    "StoryCheckReport",
    "StoryEpisode",
    "StorySemanticAuditItem",
    "StorySemanticVerificationOutput",
    "StoryVerificationResult",
    "VerifiedLesson",
]
