"""Celery background tasks for LexiLight Phase 3."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.ai.schemas.lessons import LessonExtractionOutput, VerifiedLesson
from app.ai.schemas.story import StoryCanon, StoryEpisode as StoryEpisodeSchema
from app.core.exceptions import (
    AIProviderError,
    OptimisticLockError,
    ResourceNotFoundError,
    SpendingLimitExceededError,
)
from app.core.logging import get_logger, redact_secrets
from app.models.book import Book, Chapter, Lesson
from app.models.progress import ProcessingJob
from app.models.story import StoryBible
from app.pipelines.chapter_detection import extract_chapter_content
from app.pipelines.learning_generation import generate_learning_pack
from app.pipelines.lesson_extraction import extract_lessons
from app.pipelines.story_bible import default_story_canon
from app.pipelines.story_generation import generate_story_episode
from app.pipelines.story_verification import verify_story_episode
from app.services.budget_service import PersistentAIGateway
from app.services.pipeline_service import (
    _chapter_to_boundary,
    _lesson_rows_to_verified,
    execute_book_pipeline_job,
    execute_chapter_pipeline_job,
    persist_learning_pack,
    run_chapter_detection_stage,
    run_lesson_extraction_and_verification,
    run_pdf_extraction_stage,
)
from app.services.sequencing_service import (
    JOB_STATUS_COMPLETED,
    JOB_STATUS_FAILED,
    JOB_STATUS_PENDING,
    JOB_STATUS_PROCESSING,
    build_state_with_failed_recaps,
)
from app.worker.celery_app import celery_app, get_worker_runtime

_LOGGER = get_logger("worker.tasks")

RETRYABLE_EXCEPTIONS = (
    AIProviderError,
    OptimisticLockError,
    ConnectionError,
    TimeoutError,
    OperationalError,
)


def _record_job_task_start(job_id: uuid.UUID, task_id: str | None) -> None:
    runtime = get_worker_runtime()
    db = runtime.session_factory()
    try:
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
        if job is not None and task_id:
            job.celery_task_id = task_id
            db.commit()
    finally:
        db.close()


def _record_job_retry_or_failure(
    job_id: uuid.UUID,
    *,
    exc: Exception,
    retry_count: int,
    will_retry: bool,
) -> None:
    runtime = get_worker_runtime()
    safe_err = redact_secrets(str(exc), (runtime.settings.sarvam_api_key,))
    db = runtime.session_factory()
    try:
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
        if job is None:
            return
        job.retry_count = retry_count
        job.error_message = safe_err
        if will_retry:
            job.status = JOB_STATUS_PENDING
            job.current_stage = f"retrying_attempt_{retry_count}"
        else:
            job.status = JOB_STATUS_FAILED
            job.current_stage = "failed"
            job.completed_at = datetime.now(timezone.utc)
            if job.chapter_id is not None:
                chapter = db.scalar(select(Chapter).where(Chapter.id == job.chapter_id))
                if chapter is not None and chapter.status == "processing":
                    chapter.status = "failed"
        db.commit()
    finally:
        db.close()


def _handle_soft_timeout(job_id: uuid.UUID) -> None:
    runtime = get_worker_runtime()
    db = runtime.session_factory()
    try:
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
        if job is not None:
            job.status = JOB_STATUS_FAILED
            job.current_stage = "timeout"
            job.error_message = "Task exceeded configured soft time limit."
            job.completed_at = datetime.now(timezone.utc)
            if job.chapter_id is not None:
                chapter = db.scalar(select(Chapter).where(Chapter.id == job.chapter_id))
                if chapter is not None and chapter.status == "processing":
                    chapter.status = "failed"
            db.commit()
    finally:
        db.close()


def _dispatch_next_chapter_job(next_job_id: uuid.UUID) -> None:
    process_chapter_task.delay(str(next_job_id))


@celery_app.task(bind=True, name="lexilight.process_book")
def process_book_task(self, job_id: str, book_id: str) -> dict:
    """Process a book: PDF extraction + chapter detection."""
    parsed_job_id = uuid.UUID(job_id)
    runtime = get_worker_runtime()
    _record_job_task_start(parsed_job_id, getattr(self.request, "id", None))
    try:
        execute_book_pipeline_job(
            job_id=parsed_job_id,
            session_factory=runtime.session_factory,
            settings=runtime.settings,
            storage=runtime.storage,
        )
        return {"job_id": job_id, "book_id": book_id, "status": JOB_STATUS_COMPLETED}
    except SoftTimeLimitExceeded:
        _handle_soft_timeout(parsed_job_id)
        raise
    except RETRYABLE_EXCEPTIONS as exc:
        if isinstance(exc, AIProviderError) and not exc.retryable:
            _record_job_retry_or_failure(
                parsed_job_id, exc=exc, retry_count=self.request.retries, will_retry=False
            )
            raise
        max_retries = runtime.settings.celery_max_retries
        will_retry = self.request.retries < max_retries
        _record_job_retry_or_failure(
            parsed_job_id,
            exc=exc,
            retry_count=self.request.retries + (1 if will_retry else 0),
            will_retry=will_retry,
        )
        if will_retry:
            countdown = min(2 ** self.request.retries * 5, runtime.settings.celery_retry_backoff_max)
            raise self.retry(exc=exc, countdown=countdown, max_retries=max_retries)
        raise


@celery_app.task(bind=True, name="lexilight.extract_pdf")
def extract_pdf_task(self, job_id: str, book_id: str) -> dict:
    """Extract PDF pages and metadata for a Book."""
    runtime = get_worker_runtime()
    parsed_book_id = uuid.UUID(book_id)
    db = runtime.session_factory()
    try:
        book = db.scalar(select(Book).where(Book.id == parsed_book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {book_id} not found.")
        extracted = run_pdf_extraction_stage(db, book=book, storage=runtime.storage)
        return {
            "job_id": job_id,
            "book_id": book_id,
            "total_pages": extracted.total_pages,
            "empty_pages": extracted.empty_pages,
        }
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.detect_chapters")
def detect_chapters_task(self, job_id: str, book_id: str) -> dict:
    """Detect and persist chapters for a Book."""
    runtime = get_worker_runtime()
    parsed_book_id = uuid.UUID(book_id)
    db = runtime.session_factory()
    try:
        book = db.scalar(select(Book).where(Book.id == parsed_book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {book_id} not found.")
        extracted = run_pdf_extraction_stage(db, book=book, storage=runtime.storage)
        chapters = run_chapter_detection_stage(db, book=book, extracted_book=extracted)
        return {
            "job_id": job_id,
            "book_id": book_id,
            "chapters_detected": len(chapters),
        }
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.extract_lessons")
def extract_lessons_task(self, job_id: str, chapter_id: str) -> dict:
    """Extract candidate lessons from a chapter."""
    runtime = get_worker_runtime()
    parsed_chapter_id = uuid.UUID(chapter_id)
    db = runtime.session_factory()
    try:
        chapter = db.scalar(select(Chapter).where(Chapter.id == parsed_chapter_id))
        if chapter is None:
            raise ResourceNotFoundError(f"Chapter {chapter_id} not found.")
        book = db.scalar(select(Book).where(Book.id == chapter.book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {chapter.book_id} not found.")
        extracted = run_pdf_extraction_stage(db, book=book, storage=runtime.storage)
        content = extract_chapter_content(extracted, _chapter_to_boundary(chapter))
        provider = runtime.provider_factory() if runtime.provider_factory else None
        gateway = PersistentAIGateway(
            settings=runtime.settings,
            session_factory=runtime.session_factory,
            chapter_id=chapter.id,
            provider=provider,
        )
        extraction: LessonExtractionOutput = extract_lessons(
            content, gateway, book_id=str(book.id), user_id=str(book.user_id)
        )
        return extraction.model_dump()
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.verify_lessons")
def verify_lessons_task(self, job_id: str, chapter_id: str) -> dict:
    """Extract & verify lessons for a chapter and persist verified/rejected rows."""
    parsed_job_id = uuid.UUID(job_id)
    parsed_chapter_id = uuid.UUID(chapter_id)
    runtime = get_worker_runtime()
    _record_job_task_start(parsed_job_id, getattr(self.request, "id", None))
    db = runtime.session_factory()
    job: ProcessingJob | None = None
    try:
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == parsed_job_id))
        chapter = db.scalar(select(Chapter).where(Chapter.id == parsed_chapter_id))
        if chapter is None:
            raise ResourceNotFoundError(f"Chapter {chapter_id} not found.")
        book = db.scalar(select(Book).where(Book.id == chapter.book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {chapter.book_id} not found.")

        if job is not None:
            job.status = JOB_STATUS_PROCESSING
            job.started_at = job.started_at or datetime.now(timezone.utc)
            job.current_stage = "verifying_lessons"
            db.commit()

        verified, _, rejected_count = run_lesson_extraction_and_verification(
            db,
            book=book,
            chapter=chapter,
            user_id=book.user_id,
            session_factory=runtime.session_factory,
            settings=runtime.settings,
            storage=runtime.storage,
            provider_factory=runtime.provider_factory,
            job=job,
            force_reextract=False,
        )
        if job is not None:
            job.status = JOB_STATUS_COMPLETED
            job.current_stage = "completed"
            job.completed_at = datetime.now(timezone.utc)
            job.result_summary = {
                "verified_lessons_count": len(verified),
                "rejected_lessons_count": rejected_count,
            }
            db.commit()
        return {
            "job_id": job_id,
            "chapter_id": chapter_id,
            "verified_lessons_count": len(verified),
        }
    except SoftTimeLimitExceeded:
        _handle_soft_timeout(parsed_job_id)
        raise
    except RETRYABLE_EXCEPTIONS as exc:
        if isinstance(exc, AIProviderError) and not exc.retryable:
            _record_job_retry_or_failure(
                parsed_job_id, exc=exc, retry_count=self.request.retries, will_retry=False
            )
            raise
        max_retries = runtime.settings.celery_max_retries
        will_retry = self.request.retries < max_retries
        _record_job_retry_or_failure(
            parsed_job_id,
            exc=exc,
            retry_count=self.request.retries + (1 if will_retry else 0),
            will_retry=will_retry,
        )
        if will_retry:
            countdown = min(2 ** self.request.retries * 5, runtime.settings.celery_retry_backoff_max)
            raise self.retry(exc=exc, countdown=countdown, max_retries=max_retries)
        raise
    except Exception as exc:
        _record_job_retry_or_failure(
            parsed_job_id, exc=exc, retry_count=self.request.retries, will_retry=False
        )
        raise
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.generate_story")
def generate_story_task(self, job_id: str, chapter_id: str) -> dict:
    """Generate a candidate story episode from verified lessons and last valid state."""
    runtime = get_worker_runtime()
    parsed_chapter_id = uuid.UUID(chapter_id)
    db = runtime.session_factory()
    try:
        chapter = db.scalar(select(Chapter).where(Chapter.id == parsed_chapter_id))
        if chapter is None:
            raise ResourceNotFoundError(f"Chapter {chapter_id} not found.")
        book = db.scalar(select(Book).where(Book.id == chapter.book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {chapter.book_id} not found.")
        lesson_rows = db.scalars(
            select(Lesson).where(
                Lesson.chapter_id == chapter.id,
                Lesson.verification_status == "verified",
            )
        ).all()
        verified: list[VerifiedLesson] = _lesson_rows_to_verified(list(lesson_rows))
        bible = db.scalar(select(StoryBible).where(StoryBible.book_id == book.id))
        canon = (
            StoryCanon.model_validate(bible.canon_data)
            if bible is not None
            else default_story_canon(book.title)
        )
        if bible is not None:
            state, _ = build_state_with_failed_recaps(
                db, bible=bible, target_chapter_index=chapter.chapter_index
            )
        else:
            from app.ai.schemas.story import DynamicStoryState

            state = DynamicStoryState()

        provider = runtime.provider_factory() if runtime.provider_factory else None
        gateway = PersistentAIGateway(
            settings=runtime.settings,
            session_factory=runtime.session_factory,
            chapter_id=chapter.id,
            provider=provider,
        )
        episode = generate_story_episode(
            chapter_index=chapter.chapter_index,
            chapter_title=chapter.title,
            verified_lessons=verified,
            canon=canon,
            dynamic_state=state,
            gateway=gateway,
            book_id=str(book.id),
            user_id=str(book.user_id),
        )
        return episode.model_dump()
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.validate_story")
def validate_story_task(self, job_id: str, chapter_id: str, episode_data: dict) -> dict:
    """Validate a candidate story episode against verified lessons and story canon/state."""
    runtime = get_worker_runtime()
    parsed_chapter_id = uuid.UUID(chapter_id)
    db = runtime.session_factory()
    try:
        chapter = db.scalar(select(Chapter).where(Chapter.id == parsed_chapter_id))
        if chapter is None:
            raise ResourceNotFoundError(f"Chapter {chapter_id} not found.")
        book = db.scalar(select(Book).where(Book.id == chapter.book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {chapter.book_id} not found.")
        lesson_rows = db.scalars(
            select(Lesson).where(
                Lesson.chapter_id == chapter.id,
                Lesson.verification_status == "verified",
            )
        ).all()
        verified = _lesson_rows_to_verified(list(lesson_rows))
        bible = db.scalar(select(StoryBible).where(StoryBible.book_id == book.id))
        canon = (
            StoryCanon.model_validate(bible.canon_data)
            if bible is not None
            else default_story_canon(book.title)
        )
        if bible is not None:
            state, _ = build_state_with_failed_recaps(
                db, bible=bible, target_chapter_index=chapter.chapter_index
            )
        else:
            from app.ai.schemas.story import DynamicStoryState

            state = DynamicStoryState()

        provider = runtime.provider_factory() if runtime.provider_factory else None
        gateway = PersistentAIGateway(
            settings=runtime.settings,
            session_factory=runtime.session_factory,
            chapter_id=chapter.id,
            provider=provider,
        )
        episode = StoryEpisodeSchema.model_validate(episode_data)
        result = verify_story_episode(
            episode=episode,
            verified_lessons=verified,
            canon=canon,
            dynamic_state=state,
            gateway=gateway,
            book_id=str(book.id),
            user_id=str(book.user_id),
        )
        return result.model_dump()
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.generate_recall")
def generate_recall_task(self, job_id: str, chapter_id: str) -> dict:
    """Generate and persist active recall questions for a chapter."""
    runtime = get_worker_runtime()
    parsed_chapter_id = uuid.UUID(chapter_id)
    db = runtime.session_factory()
    try:
        chapter = db.scalar(select(Chapter).where(Chapter.id == parsed_chapter_id))
        if chapter is None:
            raise ResourceNotFoundError(f"Chapter {chapter_id} not found.")
        book = db.scalar(select(Book).where(Book.id == chapter.book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {chapter.book_id} not found.")
        lesson_rows = db.scalars(
            select(Lesson).where(
                Lesson.chapter_id == chapter.id,
                Lesson.verification_status == "verified",
            )
        ).all()
        verified = _lesson_rows_to_verified(list(lesson_rows))
        by_code = {row.lesson_code: row for row in lesson_rows}
        provider = runtime.provider_factory() if runtime.provider_factory else None
        gateway = PersistentAIGateway(
            settings=runtime.settings,
            session_factory=runtime.session_factory,
            chapter_id=chapter.id,
            provider=provider,
        )
        pack = generate_learning_pack(
            chapter_index=chapter.chapter_index,
            chapter_title=chapter.title,
            verified_lessons=verified,
            gateway=gateway,
            book_id=str(book.id),
            user_id=str(book.user_id),
        )
        persist_learning_pack(
            db,
            book=book,
            chapter=chapter,
            learning_pack=pack,
            lesson_rows_by_code=by_code,
            persist_recall=True,
            persist_case_study=False,
        )
        return {
            "job_id": job_id,
            "chapter_id": chapter_id,
            "recall_questions_count": len(pack.recall_questions),
        }
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.generate_case_study")
def generate_case_study_task(self, job_id: str, chapter_id: str) -> dict:
    """Generate and persist a practical case study for a chapter."""
    runtime = get_worker_runtime()
    parsed_chapter_id = uuid.UUID(chapter_id)
    db = runtime.session_factory()
    try:
        chapter = db.scalar(select(Chapter).where(Chapter.id == parsed_chapter_id))
        if chapter is None:
            raise ResourceNotFoundError(f"Chapter {chapter_id} not found.")
        book = db.scalar(select(Book).where(Book.id == chapter.book_id))
        if book is None:
            raise ResourceNotFoundError(f"Book {chapter.book_id} not found.")
        lesson_rows = db.scalars(
            select(Lesson).where(
                Lesson.chapter_id == chapter.id,
                Lesson.verification_status == "verified",
            )
        ).all()
        verified = _lesson_rows_to_verified(list(lesson_rows))
        by_code = {row.lesson_code: row for row in lesson_rows}
        provider = runtime.provider_factory() if runtime.provider_factory else None
        gateway = PersistentAIGateway(
            settings=runtime.settings,
            session_factory=runtime.session_factory,
            chapter_id=chapter.id,
            provider=provider,
        )
        pack = generate_learning_pack(
            chapter_index=chapter.chapter_index,
            chapter_title=chapter.title,
            verified_lessons=verified,
            gateway=gateway,
            book_id=str(book.id),
            user_id=str(book.user_id),
        )
        persist_learning_pack(
            db,
            book=book,
            chapter=chapter,
            learning_pack=pack,
            lesson_rows_by_code=by_code,
            persist_recall=False,
            persist_case_study=True,
        )
        return {
            "job_id": job_id,
            "chapter_id": chapter_id,
            "case_study_title": pack.case_study.title,
        }
    finally:
        db.close()


@celery_app.task(bind=True, name="lexilight.process_chapter")
def process_chapter_task(self, job_id: str) -> dict:
    """Orchestrate a chapter's full pipeline with retries, timeouts, and N+1 sequencing."""
    parsed_job_id = uuid.UUID(job_id)
    runtime = get_worker_runtime()
    _record_job_task_start(parsed_job_id, getattr(self.request, "id", None))

    try:
        execute_chapter_pipeline_job(
            job_id=parsed_job_id,
            session_factory=runtime.session_factory,
            settings=runtime.settings,
            storage=runtime.storage,
            provider_factory=runtime.provider_factory,
            dispatch_next_callback=_dispatch_next_chapter_job,
        )
        return {"job_id": job_id, "status": "done"}
    except SoftTimeLimitExceeded:
        _handle_soft_timeout(parsed_job_id)
        raise
    except SpendingLimitExceededError as exc:
        _record_job_retry_or_failure(
            parsed_job_id, exc=exc, retry_count=self.request.retries, will_retry=False
        )
        raise
    except RETRYABLE_EXCEPTIONS as exc:
        if isinstance(exc, AIProviderError) and not exc.retryable:
            _record_job_retry_or_failure(
                parsed_job_id, exc=exc, retry_count=self.request.retries, will_retry=False
            )
            raise
        max_retries = runtime.settings.celery_max_retries
        will_retry = self.request.retries < max_retries
        _record_job_retry_or_failure(
            parsed_job_id,
            exc=exc,
            retry_count=self.request.retries + (1 if will_retry else 0),
            will_retry=will_retry,
        )
        if will_retry:
            countdown = min(2 ** self.request.retries * 5, runtime.settings.celery_retry_backoff_max)
            raise self.retry(exc=exc, countdown=countdown, max_retries=max_retries)
        raise
