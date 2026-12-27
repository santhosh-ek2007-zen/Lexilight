"""Framework-agnostic chapter processing pipeline service.

NOTE ON DURABILITY:
When triggered via FastAPI `BackgroundTasks`, this pipeline executes in-process
in the web worker and is NOT durable across server restarts or process crashes.
An in-flight job interrupted by a restart will remain in `queued` or `running`
status until retried. Because this module has zero dependency on FastAPI, the
exact same `execute_chapter_pipeline_job` entrypoint can be invoked directly by
a Celery worker in a later phase for durable distributed execution.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.base import AIProvider
from app.ai.schemas.story import DynamicStoryState, StoryCanon
from app.core.config import Settings
from app.core.exceptions import (
    AIProviderError,
    AIValidationError,
    LexiLightError,
    SpendingLimitExceededError,
)
from app.core.logging import get_logger, redact_secrets
from app.models.book import Book, Chapter, Lesson
from app.models.learning import CaseStudy, RecallQuestion
from app.models.progress import ProcessingJob
from app.models.story import StoryBible, StoryEpisode, StoryLessonLink, StoryState
from app.pipelines.chapter_detection import ChapterBoundary, extract_chapter_content
from app.pipelines.learning_generation import generate_learning_pack
from app.pipelines.lesson_extraction import extract_lessons
from app.pipelines.lesson_verification import verify_lessons
from app.pipelines.pdf_extraction import extract_pdf
from app.pipelines.story_bible import StoryBibleManager, default_story_canon
from app.pipelines.story_verification import generate_and_verify_episode
from app.services.budget_service import PersistentAIGateway
from app.storage.local import PrivateLocalStorage

_LOGGER = get_logger("services.pipeline")


def _update_job_stage(
    db: Session,
    job: ProcessingJob,
    *,
    status: str | None = None,
    stage: str | None = None,
) -> None:
    if status is not None:
        job.status = status
    if stage is not None:
        job.current_stage = stage
    db.commit()


def execute_chapter_pipeline_job(
    *,
    job_id: uuid.UUID,
    session_factory: sessionmaker[Session],
    settings: Settings,
    storage: PrivateLocalStorage,
    provider_factory: Callable[[], AIProvider] | None = None,
) -> None:
    """Execute the complete Phase 1 pipeline for a queued ProcessingJob without FastAPI."""
    db = session_factory()
    job: ProcessingJob | None = None
    chapter: Chapter | None = None
    book: Book | None = None

    try:
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
        if job is None:
            _LOGGER.error("ProcessingJob %s not found.", job_id)
            return

        book = db.scalar(select(Book).where(Book.id == job.book_id))
        chapter = db.scalar(select(Chapter).where(Chapter.id == job.chapter_id))
        if book is None or chapter is None:
            job.status = "failed"
            job.error_message = "Book or chapter was deleted before processing began."
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        job.current_stage = "extracting_chapter"
        chapter.status = "processing"
        db.commit()

        pdf_path = storage.resolve_path(book.storage_key)
        extracted_book = extract_pdf(pdf_path)
        boundary = ChapterBoundary(
            chapter_index=chapter.chapter_index,
            title=chapter.title,
            start_page=chapter.start_page,
            end_page=chapter.end_page,
            confidence=(
                chapter.confidence if chapter.confidence in ("high", "medium", "low") else "high"
            ),
            detection_source=(
                chapter.detection_source
                if chapter.detection_source in ("heading_pattern", "fallback_full_book", "manual")
                else "manual"
            ),
            confirmed=chapter.confirmed,
        )
        chapter_content = extract_chapter_content(extracted_book, boundary)

        provider = provider_factory() if provider_factory is not None else None
        gateway = PersistentAIGateway(
            settings=settings,
            session_factory=session_factory,
            chapter_id=chapter.id,
            provider=provider,
        )

        book_id_str = str(book.id)
        user_id_str = str(job.user_id)

        _update_job_stage(db, job, stage="extracting_lessons")
        extraction = extract_lessons(
            chapter_content, gateway, book_id=book_id_str, user_id=user_id_str
        )

        _update_job_stage(db, job, stage="verifying_lessons")
        verification = verify_lessons(
            extraction, chapter_content, gateway, book_id=book_id_str, user_id=user_id_str
        )

        # Clear any prior chapter artifacts cleanly before persisting new run results.
        db.execute(delete(StoryEpisode).where(StoryEpisode.chapter_id == chapter.id))
        db.execute(delete(RecallQuestion).where(RecallQuestion.chapter_id == chapter.id))
        db.execute(delete(CaseStudy).where(CaseStudy.chapter_id == chapter.id))
        db.execute(delete(Lesson).where(Lesson.chapter_id == chapter.id))
        db.flush()

        lesson_rows_by_code: dict[str, Lesson] = {}
        for vl in verification.verified_lessons:
            row = Lesson(
                book_id=book.id,
                chapter_id=chapter.id,
                lesson_code=vl.lesson_id,
                concept=vl.concept,
                explanation=vl.explanation,
                source_quote=vl.source_quote,
                source_pages=vl.source_pages,
                importance=vl.importance,
                verification_status="verified",
                programmatic_evidence=vl.programmatic_evidence.model_dump(),
                semantic_evidence=vl.semantic_evidence.model_dump(),
                rejection_reasons=None,
            )
            db.add(row)
            lesson_rows_by_code[vl.lesson_id] = row

        for rl in verification.rejected_lessons:
            db.add(
                Lesson(
                    book_id=book.id,
                    chapter_id=chapter.id,
                    lesson_code=rl.lesson.lesson_id,
                    concept=rl.lesson.concept,
                    explanation=rl.lesson.explanation,
                    source_quote=rl.lesson.source_quote,
                    source_pages=rl.lesson.source_pages,
                    importance=rl.lesson.importance,
                    verification_status="rejected",
                    programmatic_evidence=rl.programmatic_detail.model_dump(),
                    semantic_evidence=(
                        rl.semantic_detail.model_dump() if rl.semantic_detail else None
                    ),
                    rejection_reasons=rl.reasons,
                )
            )
        db.commit()

        if not verification.verified_lessons:
            chapter.status = "failed"
            job.status = "failed"
            job.current_stage = "failed"
            job.error_message = (
                f"Zero lessons passed verification for Chapter {chapter.chapter_index}. "
                "Cannot generate a story episode without verified lessons."
            )
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

        _update_job_stage(db, job, stage="generating_story")

        bible = db.scalar(select(StoryBible).where(StoryBible.book_id == book.id))
        if bible is None:
            canon = default_story_canon(book.title)
            bible = StoryBible(
                book_id=book.id,
                canon_id=canon.bible_id,
                title=canon.title,
                canon_data=canon.model_dump(),
            )
            db.add(bible)
            db.flush()
        else:
            canon = StoryCanon.model_validate(bible.canon_data)

        latest_state_row = db.scalar(
            select(StoryState)
            .where(StoryState.story_bible_id == bible.id)
            .order_by(StoryState.version.desc())
            .limit(1)
        )
        initial_state = (
            DynamicStoryState.model_validate(latest_state_row.state_data)
            if latest_state_row is not None
            else DynamicStoryState()
        )
        bible_manager = StoryBibleManager(canon=canon, initial_state=initial_state)

        story_outcome = generate_and_verify_episode(
            chapter_index=chapter.chapter_index,
            chapter_title=chapter.title,
            verified_lessons=verification.verified_lessons,
            bible_manager=bible_manager,
            gateway=gateway,
            book_id=book_id_str,
            user_id=user_id_str,
        )

        if story_outcome.status == "validated" and story_outcome.episode is not None:
            ep = story_outcome.episode
            ep_row = StoryEpisode(
                book_id=book.id,
                chapter_id=chapter.id,
                story_bible_id=bible.id,
                episode_code=ep.episode_id,
                chapter_index=chapter.chapter_index,
                episode_title=ep.episode_title,
                narrative_text=ep.narrative_text,
                episode_summary=ep.episode_summary,
                status="validated",
                human_review_required=False,
                attempts_used=story_outcome.attempts_used,
                verification_history=[v.model_dump() for v in story_outcome.verification_history],
                proposed_state_update=ep.proposed_state_update.model_dump(),
                state_version_after=story_outcome.updated_state.version,
                fallback_data=None,
            )
            db.add(ep_row)
            db.flush()

            for mapping in ep.lesson_mappings:
                lesson_row = lesson_rows_by_code.get(mapping.lesson_id)
                if lesson_row is not None:
                    db.add(
                        StoryLessonLink(
                            story_episode_id=ep_row.id,
                            lesson_id=lesson_row.id,
                            story_passage=mapping.story_passage,
                            how_lesson_is_taught=mapping.how_lesson_is_taught,
                        )
                    )

            db.add(
                StoryState(
                    story_bible_id=bible.id,
                    book_id=book.id,
                    version=story_outcome.updated_state.version,
                    last_validated_episode_id=ep_row.id,
                    last_validated_chapter_index=chapter.chapter_index,
                    state_data=story_outcome.updated_state.model_dump(),
                )
            )
            chapter.status = "validated"
        else:
            fallback_payload = (
                story_outcome.fallback.model_dump() if story_outcome.fallback else None
            )
            db.add(
                StoryEpisode(
                    book_id=book.id,
                    chapter_id=chapter.id,
                    story_bible_id=bible.id,
                    episode_code=f"ch{chapter.chapter_index:02d}_fallback",
                    chapter_index=chapter.chapter_index,
                    episode_title=f"Verified Lessons — {chapter.title}",
                    narrative_text="",
                    episode_summary="",
                    status="needs_human_review",
                    human_review_required=True,
                    attempts_used=story_outcome.attempts_used,
                    verification_history=[v.model_dump() for v in story_outcome.verification_history],
                    proposed_state_update=None,
                    state_version_after=story_outcome.updated_state.version,
                    fallback_data=fallback_payload,
                )
            )
            chapter.status = "needs_human_review"

        db.commit()

        _update_job_stage(db, job, stage="generating_learning_pack")
        learning_pack = None
        try:
            learning_pack = generate_learning_pack(
                chapter_index=chapter.chapter_index,
                chapter_title=chapter.title,
                verified_lessons=verification.verified_lessons,
                gateway=gateway,
                book_id=book_id_str,
                user_id=user_id_str,
                episode=story_outcome.episode,
            )
        except (AIProviderError, AIValidationError, SpendingLimitExceededError) as exc:
            _LOGGER.warning(
                "Learning pack skipped/failed for chapter %s: %s",
                chapter.id,
                redact_secrets(str(exc), (settings.sarvam_api_key,)),
            )

        if learning_pack is not None:
            for q in learning_pack.recall_questions:
                linked_lesson = lesson_rows_by_code.get(q.lesson_id)
                db.add(
                    RecallQuestion(
                        book_id=book.id,
                        chapter_id=chapter.id,
                        lesson_id=linked_lesson.id if linked_lesson else None,
                        question_code=q.question_id,
                        question=q.question,
                        expected_answer_points=q.expected_answer_points,
                        explanation_feedback=q.explanation_feedback,
                        difficulty=q.difficulty,
                    )
                )
            cs = learning_pack.case_study
            db.add(
                CaseStudy(
                    book_id=book.id,
                    chapter_id=chapter.id,
                    title=cs.title,
                    scenario=cs.scenario,
                    challenge_question=cs.challenge_question,
                    key_principles_to_apply=cs.key_principles_to_apply,
                    sample_response_guidance=cs.sample_response_guidance,
                    linked_lesson_codes=cs.linked_lesson_ids,
                    expected_learning_outcomes=learning_pack.expected_learning_outcomes,
                    explanatory_feedback_guidance=learning_pack.explanatory_feedback_guidance,
                )
            )
            db.commit()

        if book.status in ("uploaded", "chapters_confirmed"):
            book.status = "ready"

        job.status = (
            "completed"
            if story_outcome.status == "validated"
            else "needs_human_review"
        )
        job.current_stage = "completed"
        job.completed_at = datetime.now(timezone.utc)
        job.result_summary = {
            "story_status": story_outcome.status,
            "verified_lessons_count": len(verification.verified_lessons),
            "rejected_lessons_count": len(verification.rejected_lessons),
            "learning_pack_generated": learning_pack is not None,
            "state_version": story_outcome.updated_state.version,
        }
        db.commit()
    except (SpendingLimitExceededError, LexiLightError, Exception) as exc:
        safe_err = redact_secrets(str(exc), (settings.sarvam_api_key,))
        _LOGGER.exception("Pipeline job %s failed: %s", job_id, safe_err)
        db.rollback()
        if job is not None:
            refreshed_job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
            if refreshed_job is not None:
                refreshed_job.status = "failed"
                refreshed_job.current_stage = "failed"
                refreshed_job.error_message = safe_err
                refreshed_job.completed_at = datetime.now(timezone.utc)
            if chapter is not None:
                refreshed_ch = db.scalar(select(Chapter).where(Chapter.id == chapter.id))
                if refreshed_ch is not None and refreshed_ch.status == "processing":
                    refreshed_ch.status = "failed"
            db.commit()
    finally:
        db.close()
