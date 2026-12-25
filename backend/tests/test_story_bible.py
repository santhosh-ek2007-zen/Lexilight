"""Tests for Story Bible canon immutability and versioned dynamic state."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.ai.schemas.story import (
    EpisodeLessonMapping,
    EpisodeStateProposal,
    StoryCheckReport,
    StoryEpisode,
    StoryVerificationResult,
)
from app.core.exceptions import PipelineError
from app.pipelines.story_bible import StoryBibleManager, default_story_canon


def _sample_episode() -> StoryEpisode:
    return StoryEpisode(
        episode_id="ep_01",
        chapter_index=1,
        episode_title="The Two-Minute Sketch",
        narrative_text="Maya opened her sketchbook for two quiet minutes before checking email. " * 6,
        lesson_mappings=[
            EpisodeLessonMapping(
                lesson_id="ch01_l01",
                story_passage="Maya opened her sketchbook for two quiet minutes before checking email.",
                how_lesson_is_taught="Shows lowering friction to start a daily habit.",
            )
        ],
        episode_summary="Maya restarts her design practice using a two-minute routine with Arjun's encouragement.",
        proposed_state_update=EpisodeStateProposal(
            new_events=["Maya restarted her morning sketch habit."],
            relationship_updates={"Maya & Arjun": "Warm mentorship at The Lantern Press"},
            character_development_updates={"Maya Lin": "Shifted from perfectionism to small daily starts"},
            active_conflicts=["Upcoming studio deadline with Elena"],
            new_plot_position="End of Episode 1: Maya has a sustainable daily starting ritual.",
            updated_rolling_summary="Maya begins rebuilding creative focus through tiny daily habits.",
        ),
    )


def test_story_bible_canon_immutability_and_versioned_commits(tmp_path: Path) -> None:
    canon = default_story_canon("Test Book")
    manager = StoryBibleManager(canon=canon)

    # Mutating returned canon copy must not mutate internal canon
    canon_copy = manager.canon
    canon_copy.world_rules.append("Allow time travel")
    assert "Allow time travel" not in manager.canon.world_rules

    assert manager.current_state.version == 0

    failed_ver = StoryVerificationResult(
        passed=False,
        checks=[StoryCheckReport(check_name="continuity", passed=False, details=["Conflict"])],
        failure_reasons=["Continuity check failed."],
    )
    episode = _sample_episode()

    # Failed episode MUST NOT update state
    with pytest.raises(PipelineError, match="unvalidated"):
        manager.commit_validated_episode_state(episode, failed_ver)
    assert manager.current_state.version == 0
    assert manager.current_state.events == []

    # Validated episode advances state to v1 and persists snapshot
    passed_ver = StoryVerificationResult(
        passed=True,
        checks=[StoryCheckReport(check_name="continuity", passed=True, details=["OK"])],
        failure_reasons=[],
    )
    new_state = manager.commit_validated_episode_state(episode, passed_ver)
    assert new_state.version == 1
    assert new_state.last_validated_episode_id == "ep_01"
    assert "Maya restarted her morning sketch habit." in new_state.events
    assert new_state.previous_episode_summary == episode.episode_summary

    saved_latest = manager.save(tmp_path / "bible")
    assert saved_latest.exists()
    assert (tmp_path / "bible" / "story_state_v1.json").exists()
    assert (tmp_path / "bible" / "story_canon.json").exists()
