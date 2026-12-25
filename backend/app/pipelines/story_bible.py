"""Story Bible separating immutable Fixed Canon from versioned Dynamic Story State."""

from __future__ import annotations

import json
from pathlib import Path

from app.ai.schemas.story import (
    CharacterProfile,
    DynamicStoryState,
    StoryCanon,
    StoryEpisode,
    StoryVerificationResult,
)
from app.core.exceptions import PipelineError
from app.core.logging import get_logger

_LOGGER = get_logger("pipelines.story_bible")


def default_story_canon(book_title: str = "LexiLight Series") -> StoryCanon:
    """Create the default immutable Story Bible canon."""
    return StoryCanon(
        bible_id="lexilight_default_canon_v1",
        title=f"{book_title} — Narrative Edition",
        setting=(
            "Harborview District, a lived-in coastal city neighborhood centered around "
            "a neighborhood design studio, a quiet corner bookshop called The Lantern Press, "
            "and the daily pressures of modern work, relationships, and personal growth."
        ),
        world_rules=[
            "Grounded contemporary realism with no supernatural or fantasy elements.",
            "Characters change gradually through realistic choices, setbacks, and reflection—not overnight miracles.",
            "Lessons must emerge from lived dilemmas, dialogue, and observable consequences rather than textbook lectures.",
            "Preserve established character backgrounds, professions, and core traits across all episodes.",
        ],
        writing_style=(
            "Warm, vivid literary fiction with crisp dialogue, sensory grounding, "
            "clear emotional stakes, and reflective moments that invite reader empathy."
        ),
        themes=["habit formation", "self-awareness", "resilience", "intentional living"],
        characters=[
            CharacterProfile(
                character_id="maya_lin",
                name="Maya Lin",
                role="Protagonist",
                identity="A 29-year-old product designer trying to rebuild focus and balance after burnout.",
                personality="Curious, conscientious, sometimes overcommits and struggles with perfectionism.",
                voice_notes="Thoughtful, observant, self-questioning under pressure.",
            ),
            CharacterProfile(
                character_id="arjun_rao",
                name="Arjun Rao",
                role="Mentor & Friend",
                identity="Owner of The Lantern Press bookshop and a former operations director.",
                personality="Calm, observant, pragmatic, asks sharp questions instead of giving preachy advice.",
                voice_notes="Dry humor, grounded metaphors, patient listener.",
            ),
            CharacterProfile(
                character_id="elena_vance",
                name="Elena Vance",
                role="Colleague & Foil",
                identity="Senior studio lead who thrives on speed and high expectations.",
                personality="Ambitious, decisive, guarded when stressed, values measurable follow-through.",
                voice_notes="Direct, brisk, pragmatic.",
            ),
        ],
    )


def load_story_canon(path: str | Path) -> StoryCanon:
    """Load and validate an immutable Story Canon JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return StoryCanon.model_validate(data)


def load_dynamic_state(path: str | Path) -> DynamicStoryState:
    """Load and validate a DynamicStoryState JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return DynamicStoryState.model_validate(data)


class StoryBibleManager:
    """Manages immutable canon and versioned dynamic state transitions."""

    def __init__(
        self,
        canon: StoryCanon,
        initial_state: DynamicStoryState | None = None,
    ) -> None:
        self._canon = canon.model_copy(deep=True)
        start_state = (initial_state or DynamicStoryState()).model_copy(deep=True)
        self._history: list[DynamicStoryState] = [start_state]

    @property
    def canon(self) -> StoryCanon:
        """Return a deep copy of the fixed canon so callers cannot mutate it."""
        return self._canon.model_copy(deep=True)

    @property
    def current_state(self) -> DynamicStoryState:
        """Return a deep copy of the latest validated dynamic story state."""
        return self._history[-1].model_copy(deep=True)

    @property
    def state_history(self) -> list[DynamicStoryState]:
        """Return all versioned dynamic states recorded so far."""
        return [s.model_copy(deep=True) for s in self._history]

    def commit_validated_episode_state(
        self,
        episode: StoryEpisode,
        verification: StoryVerificationResult,
    ) -> DynamicStoryState:
        """Advance dynamic story state ONLY when episode validation has succeeded."""
        if not verification.passed:
            raise PipelineError(
                "Cannot update Story Bible dynamic state from an unvalidated or failed episode."
            )

        prev = self._history[-1]
        proposal = episode.proposed_state_update

        merged_events = list(prev.events)
        for event in proposal.new_events:
            if event and event not in merged_events:
                merged_events.append(event)

        merged_relationships = dict(prev.relationships)
        merged_relationships.update(proposal.relationship_updates)

        merged_dev = dict(prev.character_development)
        merged_dev.update(proposal.character_development_updates)

        next_state = DynamicStoryState(
            version=prev.version + 1,
            last_validated_episode_id=episode.episode_id,
            last_validated_chapter_index=episode.chapter_index,
            events=merged_events,
            relationships=merged_relationships,
            character_development=merged_dev,
            conflicts=list(proposal.active_conflicts),
            current_plot_position=proposal.new_plot_position,
            rolling_summary=proposal.updated_rolling_summary,
            previous_episode_summary=episode.episode_summary,
        )
        self._history.append(next_state)
        _LOGGER.info(
            "Committed Story Bible state v%d from validated episode %s.",
            next_state.version,
            episode.episode_id,
        )
        return next_state.model_copy(deep=True)

    def save(self, directory: str | Path) -> Path:
        """Persist fixed canon, latest state, and versioned state snapshot."""
        out_dir = Path(directory)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "story_canon.json").write_text(
            self._canon.model_dump_json(indent=2), encoding="utf-8"
        )
        current = self._history[-1]
        latest_path = out_dir / "story_state_latest.json"
        latest_path.write_text(current.model_dump_json(indent=2), encoding="utf-8")
        (out_dir / f"story_state_v{current.version}.json").write_text(
            current.model_dump_json(indent=2), encoding="utf-8"
        )
        return latest_path
