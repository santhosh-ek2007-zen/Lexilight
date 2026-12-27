"""Tests for story verification checks, retry behavior, and failed episode fallback."""

from __future__ import annotations

import pytest

from app.ai.providers.base import ProviderResponse
from app.ai.schemas.lessons import (
    ProgrammaticVerificationDetail,
    SemanticVerificationItem,
    VerifiedLesson,
)
from app.core.exceptions import AIProviderError, SpendingLimitExceededError
from app.pipelines.story_bible import StoryBibleManager, default_story_canon
from app.pipelines.story_verification import generate_and_verify_episode
from tests.conftest import ScriptedMockProvider, make_gateway, make_json_response


def _verified_lessons() -> list[VerifiedLesson]:
    return [
        VerifiedLesson(
            lesson_id="ch01_l01",
            concept="Focus on Systems",
            explanation="Daily repeatable systems outperform obsessing over distant goals.",
            source_quote="Focus on the daily system you repeat rather than obsessing over a distant goal.",
            source_pages=[2],
            importance="core",
            programmatic_evidence=ProgrammaticVerificationDetail(
                lesson_id="ch01_l01",
                quote_found=True,
                pages_valid=True,
                matched_pages=[2],
            ),
            semantic_evidence=SemanticVerificationItem(
                lesson_id="ch01_l01",
                supported=True,
                meaning_preserved=True,
                approved=True,
                rationale="Supported by page 2.",
                evidence_excerpt="Focus on the daily system",
            ),
        )
    ]


def _episode_payload(
    *,
    passage_in_text: bool = True,
    verbatim_source_leak: bool = False,
) -> dict:
    passage = "Maya pinned a sticky note beside her keyboard: two minutes of sketching before opening Slack."
    body = (
        "Rain tapped against the front window of The Lantern Press as Maya Lin set her mug down. "
        "For weeks she had stared at her quarterly goals and frozen before drawing a single wireframe. "
        "Arjun Rao leaned across the counter and asked what her Tuesday morning looked like without the grand plan. "
    )
    if passage_in_text:
        body += f"{passage} "
    else:
        body += "Maya decided to ignore her routine and improvise every morning instead. "
    if verbatim_source_leak:
        body += "Focus on the daily system you repeat rather than obsessing over a distant goal. "
    body += (
        "By Friday, the small morning ritual felt automatic, and Elena noticed Maya's prototypes arriving "
        "with calmer clarity and steadier craft."
    )

    return {
        "episode_id": "ep_01",
        "chapter_index": 1,
        "episode_title": "Two Minutes Before Slack",
        "narrative_text": body,
        "lesson_mappings": [
            {
                "lesson_id": "ch01_l01",
                "story_passage": passage,
                "how_lesson_is_taught": "Maya shifts from goal anxiety to a repeatable two-minute morning system.",
            }
        ],
        "episode_summary": "With Arjun's nudge, Maya replaces goal fixation with a repeatable two-minute morning sketching system.",
        "proposed_state_update": {
            "new_events": ["Maya established a two-minute morning sketching ritual."],
            "relationship_updates": {"Maya & Elena": "Improved trust through steadier delivery"},
            "character_development_updates": {"Maya Lin": "Builds system-first creative consistency"},
            "active_conflicts": ["Upcoming client review"],
            "new_plot_position": "Maya has survived her first week of steady daily practice.",
            "updated_rolling_summary": "Maya starts building repeatable systems in Harborview District.",
        },
    }


def _semantic_pass() -> dict:
    return {
        "lesson_audits": [
            {
                "lesson_id": "ch01_l01",
                "meaningfully_taught": True,
                "meaning_preserved": True,
                "notes": "Clearly dramatized through Maya's morning ritual.",
            }
        ],
        "continuity_passed": True,
        "continuity_issues": [],
        "character_consistency_notes": "Consistent with Maya, Arjun, and Elena canon.",
        "overall_passed": True,
        "remediation_feedback": [],
    }


def _semantic_fail() -> dict:
    return {
        "lesson_audits": [
            {
                "lesson_id": "ch01_l01",
                "meaningfully_taught": False,
                "meaning_preserved": False,
                "notes": "Lesson meaning was distorted.",
            }
        ],
        "continuity_passed": False,
        "continuity_issues": ["Arjun acted out of character."],
        "character_consistency_notes": "Out of character.",
        "overall_passed": False,
        "remediation_feedback": ["Keep Arjun calm and ensure the system lesson is clearly shown."],
    }


def test_story_retry_recovers_after_failed_quote_check(test_settings) -> None:
    lessons = _verified_lessons()
    manager = StoryBibleManager(default_story_canon("Test Book"))

    provider = ScriptedMockProvider(
        [
            # Attempt 1: story_passage missing from narrative_text
            make_json_response(_episode_payload(passage_in_text=False)),
            make_json_response(_semantic_pass()),
            # Attempt 2: fixed story_passage present in narrative_text
            make_json_response(_episode_payload(passage_in_text=True)),
            make_json_response(_semantic_pass()),
        ]
    )
    gateway = make_gateway(test_settings, provider)

    outcome = generate_and_verify_episode(
        chapter_index=1,
        chapter_title="Small Habits Compound",
        verified_lessons=lessons,
        bible_manager=manager,
        gateway=gateway,
        book_id="b1",
        user_id="u1",
    )

    assert outcome.status == "validated"
    assert outcome.human_review_required is False
    assert outcome.attempts_used == 2
    assert outcome.episode is not None
    assert outcome.updated_state.version == 1
    assert manager.current_state.version == 1
    assert len(outcome.verification_history) == 2
    assert outcome.verification_history[0].passed is False
    assert outcome.verification_history[1].passed is True
    # Confirm remediation feedback was injected into attempt 2 generation prompt
    assert "CRITICAL REMEDIATION FEEDBACK" in provider.requests[2].user_prompt


def test_story_exhausts_retries_flags_review_preserves_state_and_returns_fallback(
    test_settings,
) -> None:
    lessons = _verified_lessons()
    manager = StoryBibleManager(default_story_canon("Test Book"))
    assert manager.current_state.version == 0

    provider = ScriptedMockProvider(
        [
            # Attempt 1 (initial) fails
            make_json_response(_episode_payload(verbatim_source_leak=True)),
            make_json_response(_semantic_fail()),
            # Attempt 2 (retry 1) fails
            make_json_response(_episode_payload(passage_in_text=False)),
            make_json_response(_semantic_fail()),
            # Attempt 3 (retry 2) fails
            make_json_response(_episode_payload(passage_in_text=True)),
            make_json_response(_semantic_fail()),
        ]
    )
    gateway = make_gateway(test_settings, provider)

    outcome = generate_and_verify_episode(
        chapter_index=1,
        chapter_title="Small Habits Compound",
        verified_lessons=lessons,
        bible_manager=manager,
        gateway=gateway,
        book_id="b1",
        user_id="u1",
    )

    assert outcome.status == "needs_human_review"
    assert outcome.human_review_required is True
    assert outcome.attempts_used == 3
    assert outcome.episode is None
    assert outcome.updated_state.version == 0
    assert manager.current_state.version == 0
    assert outcome.fallback is not None
    assert outcome.fallback.preserved_state_version == 0
    assert outcome.fallback.verified_lessons[0]["lesson_id"] == "ch01_l01"
    assert outcome.fallback.verified_lessons[0]["source_pages"] == [2]


def test_story_verifier_ai_errors_reach_fallback_and_spending_limit_propagates(
    test_settings,
) -> None:
    lessons = _verified_lessons()
    manager = StoryBibleManager(default_story_canon("Test Book"))
    no_retry_settings = type(test_settings)(
        **{
            **test_settings.__dict__,
            "ai_max_provider_retries": 0,
            "ai_max_json_retries": 0,
        }
    )

    provider = ScriptedMockProvider(
        [
            # Attempt 1: generation succeeds, verifier fails with AIProviderError
            make_json_response(_episode_payload(passage_in_text=True)),
            AIProviderError("Upstream 503 during verification"),
            # Attempt 2: generation succeeds, verifier fails with invalid JSON -> AIValidationError
            make_json_response(_episode_payload(passage_in_text=True)),
            ProviderResponse(provider_name="mock_sarvam", model="sarvam-105b", content="not-json"),
            # Attempt 3: generation fails with AIProviderError
            AIProviderError("Upstream timeout during generation"),
        ]
    )
    gateway = make_gateway(no_retry_settings, provider)

    outcome = generate_and_verify_episode(
        chapter_index=1,
        chapter_title="Small Habits Compound",
        verified_lessons=lessons,
        bible_manager=manager,
        gateway=gateway,
        book_id="b1",
        user_id="u1",
    )

    assert outcome.status == "needs_human_review"
    assert outcome.human_review_required is True
    assert outcome.attempts_used == 3
    assert len(outcome.verification_history) == 3
    assert outcome.updated_state.version == 0
    assert outcome.fallback is not None
    assert outcome.fallback.preserved_state_version == 0

    # SpendingLimitExceededError must NOT be caught by generate_and_verify_episode
    budget_settings = type(no_retry_settings)(
        **{
            **no_retry_settings.__dict__,
            "book_spending_limit_usd": 0.0001,
            "sarvam_input_cost_per_1m_usd": 100.0,
            "sarvam_output_cost_per_1m_usd": 100.0,
        }
    )
    provider_budget = ScriptedMockProvider(
        [
            make_json_response(_episode_payload(passage_in_text=True), prompt_tokens=10, completion_tokens=10),
        ]
    )
    gateway_budget = make_gateway(budget_settings, provider_budget)

    with pytest.raises(SpendingLimitExceededError):
        generate_and_verify_episode(
            chapter_index=1,
            chapter_title="Small Habits Compound",
            verified_lessons=lessons,
            bible_manager=manager,
            gateway=gateway_budget,
            book_id="b_tight",
            user_id="u1",
        )
