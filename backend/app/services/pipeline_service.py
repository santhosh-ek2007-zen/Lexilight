"""Framework-agnostic book and chapter processing pipeline service."""

from __future__ import annotations

import uuid
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.base import AIProvider
from app.ai.schemas.learning import LearningPack
from app.ai.schemas.lessons import (
    LessonExtractionOutput,
    ProgrammaticVerificationDetail,
    SemanticVerificationItem,
    VerifiedLesson,
)
from app.ai.schemas.story import (
    DynamicStoryState,
    EpisodeGenerationOutcome,
    StoryCanon,
)
from app.core.config import Settings
from app.core.exceptions import (
    AIProviderError,
    AIValidationError,
    LexiLightError,
    OptimisticLockError,
    PipelineError,
    SpendingLimitExceededError,
)
from app.core.logging import get_logger, redact_secrets
from app.models.book import Book, Chapter, Lesson
from app.models.learning import CaseStudy, RecallQuestion
from app.models.progress import ProcessingJob
from app.models.story import StoryBible, StoryEpisode, StoryLessonLink, StoryState
from app.pipelines.chapter_detection import (
    ChapterBoundary,
    detect_chapters,
    extract_chapter_content,
)
from app.pipelines.learning_generation import generate_learning_pack
from app.pipelines.lesson_extraction import extract_lessons
from app.pipelines.lesson_verification import verify_lessons
from app.pipelines.pdf_extraction import ExtractedBook, extract_pdf
from app.pipelines.story_bible import StoryBibleManager, default_story_canon
from app.pipelines.story_verification import generate_and_verify_episode
from app.services.budget_service import PersistentAIGateway
from app.services.sequencing_service import (
    JOB_STATUS_AWAITING_REVIEW,
    JOB_STATUS_COMPLETED,
    JOB_STATUS_FAILED,
    JOB_STATUS_PENDING,
    JOB_STATUS_PROCESSING,
    build_state_with_failed_recaps,
    commit_validated_story_state,
    claim_processing_job,
    find_next_chapter_job_to_dispatch,
    get_blocking_preceding_chapter,
)
from app.storage.local import PrivateLocalStorage

_LOGGER = get_logger("services.pipeline")

_PDF_CACHE_MAX_SIZE = 4
_pdf_cache: OrderedDict[tuple[str, int, int], ExtractedBook] = OrderedDict()
_pdf_cache_lock = Lock()


def _extract_pdf_cached(pdf_path: Path) -> ExtractedBook:
    """Extract PDF with a small in-process LRU cache keyed by path, mtime, and size."""
    resolved = pdf_path.resolve()
    stat = resolved.stat()
    cache_key = (str(resolved), stat.st_mtime_ns, stat.st_size)
    with _pdf_cache_lock:
        cached = _pdf_cache.get(cache_key)
        if cached is not None:
            _pdf_cache.move_to_end(cache_key)
            _LOGGER.info("Using cached PDF extraction for %s", resolved.name)
            return cached

    extracted = extract_pdf(resolved)
    with _pdf_cache_lock:
        _pdf_cache[cache_key] = extracted
        _pdf_cache.move_to_end(cache_key)
        while len(_pdf_cache) > _PDF_CACHE_MAX_SIZE:
            _pdf_cache.popitem(last=False)
    return extracted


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


def _chapter_to_boundary(chapter: Chapter) -> ChapterBoundary:
    return ChapterBoundary(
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


def _lesson_rows_to_verified(rows: list[Lesson]) -> list[VerifiedLesson]:
    verified: list[VerifiedLesson] = []
    for row in rows:
        prog = (
            ProgrammaticVerificationDetail.model_validate(row.programmatic_evidence)
            if row.programmatic_evidence
            else ProgrammaticVerificationDetail(
                lesson_id=row.lesson_code,
                quote_found=True,
                pages_valid=True,
                matched_pages=list(row.source_pages or [1]),
            )
        )
        sem = (
            SemanticVerificationItem.model_validate(row.semantic_evidence)
            if row.semantic_evidence
            else SemanticVerificationItem(
                lesson_id=row.lesson_code,
                supported=True,
                meaning_preserved=True,
                approved=True,
                rationale="Loaded from persisted verified lesson.",
                evidence_excerpt=row.source_quote[:120] if row.source_quote else "Verified",
            )
        )
        verified.append(
            VerifiedLesson(
                lesson_id=row.lesson_code,
                concept=row.concept,
                explanation=row.explanation,
                source_quote=row.source_quote,
                source_pages=list(row.source_pages or [1]),
                importance=(
                    row.importance
                    if row.importance in ("core", "supporting", "illustrative")
                    else "core"
                ),
                programmatic_evidence=prog,
                semantic_evidence=sem,
            )
        )
    return verified


def run_pdf_extraction_stage(
    db: Session,
    *,
    book: Book,
    storage: PrivateLocalStorage,
) -> ExtractedBook:
    """Extract PDF pages and update book metadata if needed."""
    pdf_path = storage.resolve_path(book.storage_key)
    extracted_book = _extract_pdf_cached(pdf_path)
    if book.total_pages != extracted_book.total_pages:
        book.total_pages = extracted_book.total_pages
        book.empty_pages = extracted_book.empty_pages
        db.commit()
    return extracted_book


def run_chapter_detection_stage(
    db: Session,
    *,
    book: Book,
    extracted_book: ExtractedBook,
) -> list[Chapter]:
    """Detect chapters if none are persisted yet, returning ordered Chapter rows."""
    existing = db.scalars(
        select(Chapter).where(Chapter.book_id == book.id).order_by(Chapter.chapter_index)
    ).all()
    if existing:
        return list(existing)

    detected = detect_chapters(extracted_book)
    rows: list[Chapter] = []
    for ch in detected:
        row = Chapter(
            book_id=book.id,
            chapter_index=ch.chapter_index,
            title=ch.title,
            start_page=ch.start_page,
            end_page=ch.end_page,
            confidence=ch.confidence,
            detection_source=ch.detection_source,
            confirmed=ch.confirmed,
            status="pending",
        )
        db.add(row)
        rows.append(row)
    db.commit()
    return rows


def run_lesson_extraction_and_verification(
    db: Session,
    *,
    book: Book,
    chapter: Chapter,
    user_id: uuid.UUID,
    session_factory: sessionmaker[Session],
    settings: Settings,
    storage: PrivateLocalStorage,
    provider_factory: Callable[[], AIProvider] | None = None,
    job: ProcessingJob | None = None,
    force_reextract: bool = False,
) -> tuple[list[VerifiedLesson], dict[str, Lesson], int]:
    """Extract and verify lessons for a chapter, persisting results idempotently."""
    if not force_reextract:
        existing_verified = db.scalars(
            select(Lesson).where(
                Lesson.chapter_id == chapter.id,
                Lesson.verification_status == "verified",
            )
        ).all()
        if existing_verified:
            by_code = {row.lesson_code: row for row in existing_verified}
            return _lesson_rows_to_verified(list(existing_verified)), by_code, 0

    pdf_path = storage.resolve_path(book.storage_key)
    extracted_book = _extract_pdf_cached(pdf_path)
    chapter_content = extract_chapter_content(extracted_book, _chapter_to_boundary(chapter))

    provider = provider_factory() if provider_factory is not None else None
    gateway = PersistentAIGateway(
        settings=settings,
        session_factory=session_factory,
        chapter_id=chapter.id,
        provider=provider,
    )

    if job is not None:
        _update_job_stage(db, job, stage="extracting_lessons")
    extraction: LessonExtractionOutput = extract_lessons(
        chapter_content, gateway, book_id=str(book.id), user_id=str(user_id)
    )

    if job is not None:
        _update_job_stage(db, job, stage="verifying_lessons")
    verification = verify_lessons(
        extraction, chapter_content, gateway, book_id=str(book.id), user_id=str(user_id)
    )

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
    return (
        verification.verified_lessons,
        lesson_rows_by_code,
        len(verification.rejected_lessons),
    )


def persist_learning_pack(
    db: Session,
    *,
    book: Book,
    chapter: Chapter,
    learning_pack: LearningPack,
    lesson_rows_by_code: dict[str, Lesson],
    persist_recall: bool = True,
    persist_case_study: bool = True,
) -> None:
    """Persist recall questions and/or case study idempotently for a chapter."""
    if persist_recall:
        db.execute(delete(RecallQuestion).where(RecallQuestion.chapter_id == chapter.id))
        for q in learning_pack.recall_questions:
            linked_lesson = lesson_rows_by_code.get(q.lesson_id)
            db.add(
                RecallQuestion(
                    book_id=book.id,
                    chapter_id=chapter.id,
                    lesson_id=linked_lesson.id if linked_lesson else None,
                    question_code=q.question_id,
                    question_type=q.question_type,
                    question=q.question,
                    expected_answer_points=q.expected_answer_points,
                    explanation_feedback=q.explanation_feedback,
                    difficulty=q.difficulty,
                )
            )
    if persist_case_study:
        db.execute(delete(CaseStudy).where(CaseStudy.chapter_id == chapter.id))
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


def execute_book_pipeline_job(
    *,
    job_id: uuid.UUID,
    session_factory: sessionmaker[Session],
    settings: Settings,
    storage: PrivateLocalStorage,
) -> None:
    """Execute PDF extraction and chapter detection for a book ProcessingJob."""
    db = session_factory()
    job: ProcessingJob | None = None
    try:
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
        if job is None:
            return
        book = db.scalar(select(Book).where(Book.id == job.book_id))
        if book is None:
            job.status = JOB_STATUS_FAILED
            job.error_message = "Book not found."
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

        job.status = JOB_STATUS_PROCESSING
        job.started_at = datetime.now(timezone.utc)
        job.current_stage = "extracting_pdf"
        db.commit()

        extracted = run_pdf_extraction_stage(db, book=book, storage=storage)
        _update_job_stage(db, job, stage="detecting_chapters")
        chapters = run_chapter_detection_stage(db, book=book, extracted_book=extracted)

        job.status = JOB_STATUS_COMPLETED
        job.current_stage = "completed"
        job.completed_at = datetime.now(timezone.utc)
        job.result_summary = {
            "total_pages": extracted.total_pages,
            "chapters_detected": len(chapters),
        }
        db.commit()
    except Exception as exc:
        safe_err = redact_secrets(str(exc), (settings.sarvam_api_key,))
        _LOGGER.exception("Book job %s failed: %s", job_id, safe_err)
        db.rollback()
        if job is not None:
            refreshed = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
            if refreshed is not None:
                refreshed.status = JOB_STATUS_FAILED
                refreshed.current_stage = "failed"
                refreshed.error_message = safe_err
                refreshed.completed_at = datetime.now(timezone.utc)
                db.commit()
        raise
    finally:
        db.close()


def execute_chapter_pipeline_job(
    *,
    job_id: uuid.UUID,
    session_factory: sessionmaker[Session],
    settings: Settings,
    storage: PrivateLocalStorage,
    provider_factory: Callable[[], AIProvider] | None = None,
    dispatch_next_callback: Callable[[uuid.UUID], None] | None = None,
) -> None:
    """Execute the complete Phase 1 pipeline for a pending ProcessingJob."""
    db = session_factory()
    job: ProcessingJob | None = None
    chapter: Chapter | None = None
    book: Book | None = None

    try:
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
        if job is None:
            _LOGGER.error("ProcessingJob %s not found.", job_id)
            return

        if job.status in (JOB_STATUS_COMPLETED, JOB_STATUS_AWAITING_REVIEW):
            _LOGGER.info("ProcessingJob %s already in terminal status %s.", job_id, job.status)
            return

        book = db.scalar(select(Book).where(Book.id == job.book_id))
        chapter = db.scalar(select(Chapter).where(Chapter.id == job.chapter_id))
        if book is None or chapter is None:
            job.status = JOB_STATUS_FAILED
            job.error_message = "Book or chapter was deleted before processing began."
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

        # Enforce strict sequential invariant: never generate using an unvalidated/unresolved previous chapter.
        blocking = get_blocking_preceding_chapter(
            db, book_id=book.id, chapter_index=chapter.chapter_index
        )
        if blocking is not None:
            _LOGGER.info(
                "Chapter %d (job %s) waiting for preceding Chapter %d.",
                chapter.chapter_index,
                job_id,
                blocking.chapter_index,
            )
            job.status = JOB_STATUS_PENDING
            job.current_stage = "waiting_for_previous_chapter"
            db.commit()
            return

        if not claim_processing_job(db, job_id=job.id):
            _LOGGER.info(
                "Skipping duplicate delivery for job %s; it is no longer pending.", job_id
            )
            return
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
        if job is None:
            return
        job.current_stage = "extracting_chapter"
        chapter.status = "processing"
        db.commit()

        verified_lessons, lesson_rows_by_code, rejected_count = (
            run_lesson_extraction_and_verification(
                db,
                book=book,
                chapter=chapter,
                user_id=job.user_id,
                session_factory=session_factory,
                settings=settings,
                storage=storage,
                provider_factory=provider_factory,
                job=job,
                force_reextract=False,
            )
        )

        if not verified_lessons:
            chapter.status = "failed"
            job.status = JOB_STATUS_FAILED
            job.current_stage = "failed"
            job.error_message = (
                f"Zero lessons passed verification for Chapter {chapter.chapter_index}. "
                "Cannot generate a story episode without verified lessons."
            )
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            _trigger_next_in_sequence(
                db,
                book_id=book.id,
                completed_chapter=chapter,
                completed_status=JOB_STATUS_FAILED,
                user_id=job.user_id,
                settings=settings,
                dispatch_next_callback=dispatch_next_callback,
            )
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
                state_version=0,
            )
            db.add(bible)
            db.flush()
        else:
            canon = StoryCanon.model_validate(bible.canon_data)

        initial_state, expected_state_version = build_state_with_failed_recaps(
            db,
            bible=bible,
            target_chapter_index=chapter.chapter_index,
        )
        bible_manager = StoryBibleManager(canon=canon, initial_state=initial_state)

        provider = provider_factory() if provider_factory is not None else None
        gateway = PersistentAIGateway(
            settings=settings,
            session_factory=session_factory,
            chapter_id=chapter.id,
            provider=provider,
        )

        book_id_str = str(book.id)
        user_id_str = str(job.user_id)

        story_outcome: EpisodeGenerationOutcome = generate_and_verify_episode(
            chapter_index=chapter.chapter_index,
            chapter_title=chapter.title,
            verified_lessons=verified_lessons,
            bible_manager=bible_manager,
            gateway=gateway,
            book_id=book_id_str,
            user_id=user_id_str,
        )

        db.execute(delete(StoryEpisode).where(StoryEpisode.chapter_id == chapter.id))
        db.flush()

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
                if lesson_row is None or lesson_row.id is None:
                    raise PipelineError(
                        "Story episode contains a lesson mapping that was not resolved "
                        f"to a persisted verified lesson: {mapping.lesson_id}"
                    )
                db.add(
                    StoryLessonLink(
                        story_episode_id=ep_row.id,
                        lesson_id=lesson_row.id,
                        story_passage=mapping.story_passage,
                        how_lesson_is_taught=mapping.how_lesson_is_taught,
                    )
                )

            commit_validated_story_state(
                db,
                bible=bible,
                expected_version=expected_state_version,
                updated_state=story_outcome.updated_state,
                episode_row=ep_row,
                chapter_index=chapter.chapter_index,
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
                    state_version_after=expected_state_version,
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
                verified_lessons=verified_lessons,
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
            persist_learning_pack(
                db,
                book=book,
                chapter=chapter,
                learning_pack=learning_pack,
                lesson_rows_by_code=lesson_rows_by_code,
            )

        if book.status in ("uploaded", "chapters_confirmed"):
            book.status = "ready"

        final_status = (
            JOB_STATUS_COMPLETED
            if story_outcome.status == "validated"
            else JOB_STATUS_AWAITING_REVIEW
        )
        job.status = final_status
        job.current_stage = "completed" if final_status == JOB_STATUS_COMPLETED else "awaiting_review"
        job.completed_at = datetime.now(timezone.utc)
        job.result_summary = {
            "story_status": story_outcome.status,
            "verified_lessons_count": len(verified_lessons),
            "rejected_lessons_count": rejected_count,
            "learning_pack_generated": learning_pack is not None,
            "state_version": (
                story_outcome.updated_state.version
                if story_outcome.status == "validated"
                else expected_state_version
            ),
        }
        db.commit()

        _trigger_next_in_sequence(
            db,
            book_id=book.id,
            completed_chapter=chapter,
            completed_status=final_status,
            user_id=job.user_id,
            settings=settings,
            dispatch_next_callback=dispatch_next_callback,
        )
    except (SpendingLimitExceededError, OptimisticLockError, LexiLightError, Exception) as exc:
        safe_err = redact_secrets(str(exc), (settings.sarvam_api_key,))
        _LOGGER.exception(
            "Pipeline job failed",
            extra={
                "structured_data": {
                    "processing_job_id": str(job_id),
                    "chapter_id": str(chapter.id) if chapter is not None else None,
                    "celery_task_id": job.celery_task_id if job is not None else None,
                    "retry_count": job.retry_count if job is not None else None,
                    "error_type": type(exc).__name__,
                    "error": safe_err,
                }
            },
        )
        db.rollback()
        if job is not None:
            refreshed_job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
            if refreshed_job is not None:
                refreshed_job.status = JOB_STATUS_FAILED
                refreshed_job.current_stage = "failed"
                refreshed_job.error_message = safe_err
                refreshed_job.completed_at = datetime.now(timezone.utc)
            if chapter is not None:
                refreshed_ch = db.scalar(select(Chapter).where(Chapter.id == chapter.id))
                if refreshed_ch is not None and refreshed_ch.status == "processing":
                    refreshed_ch.status = "failed"
            db.commit()
        if isinstance(exc, (AIProviderError, OptimisticLockError)):
            raise
    finally:
        db.close()


def _trigger_next_in_sequence(
    db: Session,
    *,
    book_id: uuid.UUID,
    completed_chapter: Chapter,
    completed_status: str,
    user_id: uuid.UUID,
    settings: Settings,
    dispatch_next_callback: Callable[[uuid.UUID], None] | None,
) -> None:
    """Dispatch the next pending chapter or auto-prepare N+1."""
    if dispatch_next_callback is None:
        return
    next_job = find_next_chapter_job_to_dispatch(
        db,
        book_id=book_id,
        completed_chapter=completed_chapter,
        completed_status=completed_status,
        user_id=user_id,
        settings=settings,
    )
    if next_job is not None:
        dispatch_next_callback(next_job.id)
