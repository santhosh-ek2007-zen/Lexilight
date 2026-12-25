"""Versioned prompt templates with prompt-injection boundaries."""

from app.ai.prompts.templates import (
    PromptBundle,
    build_learning_generation_prompt,
    build_lesson_extraction_prompt,
    build_lesson_semantic_verification_prompt,
    build_story_generation_prompt,
    build_story_verification_prompt,
)

__all__ = [
    "PromptBundle",
    "build_learning_generation_prompt",
    "build_lesson_extraction_prompt",
    "build_lesson_semantic_verification_prompt",
    "build_story_generation_prompt",
    "build_story_verification_prompt",
]
