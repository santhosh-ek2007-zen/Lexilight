"""Sequential episode generation from verified lessons and Story Bible state."""

from __future__ import annotations

from app.ai.gateway import AIGateway
from app.ai.prompts.templates import build_story_generation_prompt
from app.ai.schemas.lessons import VerifiedLesson
from app.ai.schemas.story import DynamicStoryState, StoryCanon, StoryEpisode
from app.core.exceptions import PipelineError
from app.core.logging import get_logger

_LOGGER = get_logger("pipelines.story_generation")


def generate_story_episode(
    *,
    chapter_index: int,
    chapter_title: str,
    verified_lessons: list[VerifiedLesson],
    canon: StoryCanon,
    dynamic_state: DynamicStoryState,
    gateway: AIGateway,
    book_id: str,
    user_id: str,
    remediation_feedback: list[str] | None = None,
) -> StoryEpisode:
    """Generate a single story episode grounded in verified lessons and validated state."""
    if not verified_lessons:
        raise PipelineError(
            "Cannot generate a story episode without at least one verified lesson."
        )

    prompt = build_story_generation_prompt(
        chapter_index=chapter_index,
        chapter_title=chapter_title,
        verified_lessons=verified_lessons,
        canon=canon,
        dynamic_state=dynamic_state,
        previous_episode_summary=dynamic_state.previous_episode_summary,
        remediation_feedback=remediation_feedback,
    )

    result = gateway.generate_structured(
        prompt,
        StoryEpisode,
        book_id=book_id,
        user_id=user_id,
        temperature=0.55 if remediation_feedback is None else 0.35,
        max_tokens=4096,
    )

    episode = result.data
    if episode.chapter_index != chapter_index:
        episode = episode.model_copy(update={"chapter_index": chapter_index})

    _LOGGER.info(
        "Generated candidate episode %s (%s) for Chapter %d.",
        episode.episode_id,
        episode.episode_title,
        chapter_index,
    )
    return episode
