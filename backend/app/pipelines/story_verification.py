"""Story episode verification, retry orchestration, and non-blocking reader fallback."""

from __future__ import annotations

from app.ai.gateway import AIGateway
from app.ai.prompts.templates import build_story_verification_prompt
from app.ai.schemas.lessons import VerifiedLesson
from app.ai.schemas.story import (
    DynamicStoryState,
    EpisodeGenerationOutcome,
    FailedEpisodeFallback,
    StoryCanon,
    StoryCheckReport,
    StoryEpisode,
    StorySemanticVerificationOutput,
    StoryVerificationResult,
)
from app.core.exceptions import AIProviderError, AIValidationError, PipelineError
from app.core.logging import get_logger
from app.pipelines.lesson_verification import normalize_for_quote_match
from app.pipelines.story_bible import StoryBibleManager
from app.pipelines.story_generation import generate_story_episode

_LOGGER = get_logger("pipelines.story_verification")

MAX_STORY_RETRIES = 2


def verify_story_episode(
    *,
    episode: StoryEpisode,
    verified_lessons: list[VerifiedLesson],
    canon: StoryCanon,
    dynamic_state: DynamicStoryState,
    gateway: AIGateway,
    book_id: str,
    user_id: str,
) -> StoryVerificationResult:
    """Run all 6 validation checks on a generated story episode."""
    checks: list[StoryCheckReport] = []
    failure_reasons: list[str] = []

    # 1. Structured output integrity
    struct_errors: list[str] = []
    if len(episode.narrative_text.strip()) < 100:
        struct_errors.append("narrative_text is too short to form a complete episode.")
    if not episode.lesson_mappings:
        struct_errors.append("lesson_mappings is empty.")
    checks.append(
        StoryCheckReport(
            check_name="structured_output",
            passed=len(struct_errors) == 0,
            details=struct_errors or ["Episode conforms to StoryEpisode schema."],
        )
    )
    failure_reasons.extend(struct_errors)

    # 2. Lesson coverage (every verified lesson must be mapped)
    expected_ids = {lesson.lesson_id for lesson in verified_lessons}
    mapped_ids = {mapping.lesson_id for mapping in episode.lesson_mappings}
    missing_ids = sorted(expected_ids - mapped_ids)
    extra_ids = sorted(mapped_ids - expected_ids)
    coverage_errors: list[str] = []
    if missing_ids:
        coverage_errors.append(f"Missing lesson_mappings for verified lesson(s): {missing_ids}")
    if extra_ids:
        coverage_errors.append(f"Unknown lesson_id(s) in lesson_mappings: {extra_ids}")
    checks.append(
        StoryCheckReport(
            check_name="lesson_coverage",
            passed=len(coverage_errors) == 0,
            details=coverage_errors or [f"All {len(expected_ids)} verified lessons mapped."],
        )
    )
    failure_reasons.extend(coverage_errors)

    # 3. Quote verification (every mapped story_passage must exist in narrative_text)
    normalized_story = normalize_for_quote_match(episode.narrative_text)
    quote_errors: list[str] = []
    for mapping in episode.lesson_mappings:
        norm_passage = normalize_for_quote_match(mapping.story_passage)
        if not norm_passage or norm_passage not in normalized_story:
            quote_errors.append(
                f"Mapped story_passage for {mapping.lesson_id} does not exist verbatim in narrative_text."
            )
    checks.append(
        StoryCheckReport(
            check_name="quote_verification",
            passed=len(quote_errors) == 0,
            details=quote_errors or ["All mapped story passages verified in narrative_text."],
        )
    )
    failure_reasons.extend(quote_errors)

    # 4. Non-verbatim source reproduction check
    verbatim_errors: list[str] = []
    for lesson in verified_lessons:
        norm_source = normalize_for_quote_match(lesson.source_quote)
        if len(norm_source) >= 45 and norm_source in normalized_story:
            verbatim_errors.append(
                f"Story copies source_quote from {lesson.lesson_id} verbatim instead of dramatizing it."
            )
    checks.append(
        StoryCheckReport(
            check_name="non_verbatim_adaptation",
            passed=len(verbatim_errors) == 0,
            details=verbatim_errors or ["Narrative adapts lessons organically without verbatim copying."],
        )
    )
    failure_reasons.extend(verbatim_errors)

    # 5 & 6. Semantic lesson preservation + continuity check via AI
    semantic_prompt = build_story_verification_prompt(
        episode=episode,
        verified_lessons=verified_lessons,
        canon=canon,
        dynamic_state=dynamic_state,
        previous_episode_summary=dynamic_state.previous_episode_summary,
    )
    semantic_result = gateway.generate_structured(
        semantic_prompt,
        StorySemanticVerificationOutput,
        book_id=book_id,
        user_id=user_id,
        temperature=0.0,
    )
    audit = semantic_result.data

    audit_by_id = {item.lesson_id: item for item in audit.lesson_audits}
    preservation_errors: list[str] = []
    for lesson in verified_lessons:
        item = audit_by_id.get(lesson.lesson_id)
        if item is None:
            preservation_errors.append(
                f"Semantic verifier omitted lesson {lesson.lesson_id}."
            )
            continue
        if not item.meaningfully_taught:
            preservation_errors.append(
                f"Lesson {lesson.lesson_id} is not meaningfully taught: {item.notes}"
            )
        if not item.meaning_preserved:
            preservation_errors.append(
                f"Lesson {lesson.lesson_id} meaning distorted: {item.notes}"
            )

    checks.append(
        StoryCheckReport(
            check_name="lesson_preservation",
            passed=len(preservation_errors) == 0,
            details=preservation_errors or ["All lessons meaningfully taught with preserved meaning."],
        )
    )
    failure_reasons.extend(preservation_errors)

    continuity_errors: list[str] = []
    if not audit.continuity_passed:
        continuity_errors.extend(
            audit.continuity_issues or ["Story continuity check failed."]
        )
    checks.append(
        StoryCheckReport(
            check_name="continuity",
            passed=len(continuity_errors) == 0,
            details=continuity_errors or [audit.character_consistency_notes],
        )
    )
    failure_reasons.extend(continuity_errors)

    if not audit.overall_passed and not (preservation_errors or continuity_errors):
        failure_reasons.extend(
            audit.remediation_feedback or ["Semantic verifier marked overall_passed=false."]
        )

    all_passed = all(c.passed for c in checks) and audit.overall_passed
    return StoryVerificationResult(
        passed=all_passed,
        checks=checks,
        failure_reasons=failure_reasons,
    )


def generate_and_verify_episode(
    *,
    chapter_index: int,
    chapter_title: str,
    verified_lessons: list[VerifiedLesson],
    bible_manager: StoryBibleManager,
    gateway: AIGateway,
    book_id: str,
    user_id: str,
    max_retries: int = MAX_STORY_RETRIES,
) -> EpisodeGenerationOutcome:
    """Run initial episode generation plus up to max_retries (2) with fallback on failure."""
    if not verified_lessons:
        raise PipelineError(
            "Cannot run story generation: zero lessons passed verification."
        )

    canon = bible_manager.canon
    prior_state = bible_manager.current_state
    verification_history: list[StoryVerificationResult] = []
    feedback: list[str] | None = None
    total_attempts = 1 + max_retries

    for attempt in range(1, total_attempts + 1):
        _LOGGER.info(
            "Story generation attempt %d/%d for Chapter %d.",
            attempt,
            total_attempts,
            chapter_index,
        )
        try:
            episode = generate_story_episode(
                chapter_index=chapter_index,
                chapter_title=chapter_title,
                verified_lessons=verified_lessons,
                canon=canon,
                dynamic_state=prior_state,
                gateway=gateway,
                book_id=book_id,
                user_id=user_id,
                remediation_feedback=feedback,
            )
        except (AIProviderError, AIValidationError) as exc:
            check_name = "structured_output" if isinstance(exc, AIValidationError) else "provider_call"
            err_msg = f"Attempt {attempt} failed during story generation: {exc}"
            _LOGGER.warning(err_msg)
            failed_result = StoryVerificationResult(
                passed=False,
                checks=[
                    StoryCheckReport(
                        check_name=check_name,
                        passed=False,
                        details=[err_msg],
                    )
                ],
                failure_reasons=[err_msg],
            )
            verification_history.append(failed_result)
            feedback = [err_msg]
            continue

        try:
            verification = verify_story_episode(
                episode=episode,
                verified_lessons=verified_lessons,
                canon=canon,
                dynamic_state=prior_state,
                gateway=gateway,
                book_id=book_id,
                user_id=user_id,
            )
        except (AIProviderError, AIValidationError) as exc:
            err_msg = f"Attempt {attempt} failed during story verification: {exc}"
            _LOGGER.warning(err_msg)
            verification = StoryVerificationResult(
                passed=False,
                checks=[
                    StoryCheckReport(
                        check_name="verification_execution",
                        passed=False,
                        details=[err_msg],
                    )
                ],
                failure_reasons=[err_msg],
            )
            verification_history.append(verification)
            feedback = [err_msg]
            continue

        verification_history.append(verification)

        if verification.passed:
            new_state = bible_manager.commit_validated_episode_state(episode, verification)
            return EpisodeGenerationOutcome(
                status="validated",
                human_review_required=False,
                attempts_used=attempt,
                episode=episode,
                verification_history=verification_history,
                updated_state=new_state,
                fallback=None,
            )

        feedback = list(verification.failure_reasons)
        _LOGGER.warning(
            "Story verification failed on attempt %d/%d: %s",
            attempt,
            total_attempts,
            "; ".join(feedback),
        )

    # All attempts failed: preserve previous valid state and return verified lessons fallback.
    last_reasons = (
        verification_history[-1].failure_reasons if verification_history else ["Unknown failure."]
    )
    fallback_lessons = [
        {
            "lesson_id": lesson.lesson_id,
            "concept": lesson.concept,
            "explanation": lesson.explanation,
            "source_quote": lesson.source_quote,
            "source_pages": lesson.source_pages,
            "importance": lesson.importance,
        }
        for lesson in verified_lessons
    ]

    _LOGGER.error(
        "Episode generation failed all %d attempts for Chapter %d; flagged for human review "
        "and preserved Story Bible state v%d.",
        total_attempts,
        chapter_index,
        prior_state.version,
    )

    return EpisodeGenerationOutcome(
        status="needs_human_review",
        human_review_required=True,
        attempts_used=total_attempts,
        episode=None,
        verification_history=verification_history,
        updated_state=bible_manager.current_state,
        fallback=FailedEpisodeFallback(
            message=(
                "Story generation could not pass quality & continuity validation after retries. "
                "Flagged for human review. Verified lessons and source references are shown below."
            ),
            verified_lessons=fallback_lessons,
            preserved_state_version=prior_state.version,
            failure_reasons=last_reasons,
        ),
    )
