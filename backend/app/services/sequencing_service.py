"""Chapter sequencing, idempotency, duplicate prevention, and story state locking."""

from __future__ import annotations

import threading
import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.schemas.story import DynamicStoryState, StoryEpisode as StoryEpisodeSchema
from app.core.config import Settings
from app.core.exceptions import ConflictError, OptimisticLockError
from app.core.logging import get_logger
from app.models.book import Book, Chapter, Lesson
from app.models.progress import ProcessingJob
from app.models.story import StoryBible, StoryEpisode, StoryState

_LOGGER = get_logger("services.sequencing")
_BOOK_PLAN_LOCKS_GUARD = threading.Lock()
_BOOK_PLAN_LOCKS: dict[uuid.UUID, threading.Lock] = {}


def _get_book_plan_lock(book_id: uuid.UUID) -> threading.Lock:
    with _BOOK_PLAN_LOCKS_GUARD:
        lock = _BOOK_PLAN_LOCKS.get(book_id)
        if lock is None:
            lock = threading.Lock()
            _BOOK_PLAN_LOCKS[book_id] = lock
        return lock

JOB_STATUS_PENDING = "pending"
JOB_STATUS_PROCESSING = "processing"
JOB_STATUS_COMPLETED = "completed"
JOB_STATUS_FAILED = "failed"
JOB_STATUS_AWAITING_REVIEW = "awaiting_review"

ACTIVE_JOB_STATUSES = (JOB_STATUS_PENDING, JOB_STATUS_PROCESSING)
RESOLVED_CHAPTER_STATUSES = ("validated", "needs_human_review", "failed")


def build_idempotency_key(
    *,
    job_type: str,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID | None,
    scope: str | None = None,
) -> str:
    """Build a deterministic idempotency key for job deduplication."""
    target = str(chapter_id) if chapter_id is not None else "book"
    suffix = f":{scope}" if scope else ""
    return f"{job_type}:{book_id}:{target}{suffix}"


def recover_stale_jobs(
    db: Session, *, book_id: uuid.UUID, stale_timeout_seconds: int
) -> int:
    """Mark timed-out in-flight jobs as failed so chapter sequences cannot deadlock."""
    if stale_timeout_seconds <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_timeout_seconds)
    stale_jobs = db.scalars(
        select(ProcessingJob).where(
            ProcessingJob.book_id == book_id,
            ProcessingJob.status == JOB_STATUS_PROCESSING,
            ProcessingJob.started_at.is_not(None),
            ProcessingJob.started_at < cutoff,
        )
    ).all()
    if not stale_jobs:
        return 0

    now = datetime.now(timezone.utc)
    for job in stale_jobs:
        job.status = JOB_STATUS_FAILED
        job.current_stage = "failed"
        job.error_message = (
            f"Job timed out after exceeding {stale_timeout_seconds}s without completion."
        )
        job.completed_at = now
        if job.chapter_id is not None:
            chapter = db.scalar(select(Chapter).where(Chapter.id == job.chapter_id))
            if chapter is not None and chapter.status == "processing":
                chapter.status = "failed"
    db.commit()
    return len(stale_jobs)


def is_chapter_story_resolved(db: Session, chapter: Chapter) -> bool:
    """Return True if a chapter has a validated episode or a terminal fallback/failure."""
    if chapter.status in RESOLVED_CHAPTER_STATUSES:
        return True
    validated = db.scalar(
        select(StoryEpisode.id).where(
            StoryEpisode.chapter_id == chapter.id,
            StoryEpisode.status == "validated",
        )
    )
    return validated is not None


def get_blocking_preceding_chapter(
    db: Session, *, book_id: uuid.UUID, chapter_index: int
) -> Chapter | None:
    """Return the earliest preceding chapter (< chapter_index) that is not yet resolved."""
    preceding = db.scalars(
        select(Chapter)
        .where(
            Chapter.book_id == book_id,
            Chapter.chapter_index < chapter_index,
        )
        .order_by(Chapter.chapter_index.asc())
    ).all()
    for ch in preceding:
        if not is_chapter_story_resolved(db, ch):
            return ch
    return None


def build_state_with_failed_recaps(
    db: Session,
    *,
    bible: StoryBible,
    target_chapter_index: int,
) -> tuple[DynamicStoryState, int]:
    """Load the last valid StoryState and append verified-lesson recaps for any failed chapters.

    Never reads or includes unvalidated/failed episode narratives.
    Returns (state_for_generation, persisted_base_version).
    """
    latest_state_row = db.scalar(
        select(StoryState)
        .where(StoryState.story_bible_id == bible.id)
        .order_by(StoryState.version.desc())
        .limit(1)
    )
    if latest_state_row is not None:
        base_state = DynamicStoryState.model_validate(latest_state_row.state_data)
        base_version = latest_state_row.version
        last_valid_idx = latest_state_row.last_validated_chapter_index or 0
    else:
        base_state = DynamicStoryState()
        base_version = 0
        last_valid_idx = 0

    skipped_chapters = db.scalars(
        select(Chapter)
        .where(
            Chapter.book_id == bible.book_id,
            Chapter.chapter_index > last_valid_idx,
            Chapter.chapter_index < target_chapter_index,
            Chapter.status.in_(("needs_human_review", "failed")),
        )
        .order_by(Chapter.chapter_index.asc())
    ).all()

    if not skipped_chapters:
        return base_state, base_version

    recap_blocks: list[str] = []
    for ch in skipped_chapters:
        verified_lessons = db.scalars(
            select(Lesson).where(
                Lesson.chapter_id == ch.id,
                Lesson.verification_status == "verified",
            )
        ).all()
        if verified_lessons:
            bullets = "; ".join(
                f"{lesson.concept}: {lesson.explanation}" for lesson in verified_lessons
            )
            recap_blocks.append(
                f"Chapter {ch.chapter_index} ({ch.title}) verified lessons recap: {bullets}"
            )

    if not recap_blocks:
        return base_state, base_version

    existing_summary = (base_state.previous_episode_summary or "").strip()
    recap_text = "\n".join(recap_blocks)
    combined_summary = (
        f"{existing_summary}\n\n{recap_text}" if existing_summary else recap_text
    )
    enriched_state = base_state.model_copy(
        update={"previous_episode_summary": combined_summary}
    )
    return enriched_state, base_version


def commit_validated_story_state(
    db: Session,
    *,
    bible: StoryBible,
    expected_version: int,
    updated_state: DynamicStoryState,
    episode_row: StoryEpisode,
    chapter_index: int,
) -> StoryState:
    """Persist one validated state transition in the caller's transaction.

    The caller must commit this session.  The Bible CAS and StoryState insert are
    deliberately kept in the same transaction so a failed insert cannot leave a
    version bump behind.
    """
    if updated_state.version != expected_version + 1:
        raise OptimisticLockError(
            f"Invalid StoryState transition for StoryBible {bible.id}: "
            f"expected next version {expected_version + 1}, "
            f"received {updated_state.version}."
        )

    bind = db.get_bind()
    locked_bible = bible
    if bind is not None and bind.dialect.name != "sqlite":
        locked_bible = db.scalar(
            select(StoryBible)
            .where(StoryBible.id == bible.id)
            .with_for_update()
        )
        if locked_bible is None:
            raise OptimisticLockError(f"StoryBible {bible.id} no longer exists.")

    cas_result = db.execute(
        update(StoryBible)
        .where(
            StoryBible.id == bible.id,
            StoryBible.state_version == expected_version,
        )
        .values(state_version=updated_state.version)
    )
    if cas_result.rowcount != 1:
        actual_version = db.scalar(
            select(StoryBible.state_version).where(StoryBible.id == bible.id)
        )
        _LOGGER.warning(
            "StoryBible optimistic lock conflict",
            extra={
                "structured_data": {
                    "story_bible_id": str(bible.id),
                    "book_id": str(bible.book_id),
                    "expected_version": expected_version,
                    "actual_version": actual_version,
                    "updated_version": updated_state.version,
                    "chapter_id": str(episode_row.chapter_id),
                }
            },
        )
        raise OptimisticLockError(
            f"Optimistic lock conflict updating StoryBible {bible.id}: "
            f"expected state_version={expected_version}, "
            f"actual state_version={actual_version}."
        )

    state_row = StoryState(
        story_bible_id=bible.id,
        book_id=locked_bible.book_id,
        version=updated_state.version,
        last_validated_episode_id=episode_row.id,
        last_validated_chapter_index=chapter_index,
        state_data=updated_state.model_dump(),
    )
    db.add(state_row)
    return state_row


def claim_processing_job(db: Session, *, job_id: uuid.UUID) -> bool:
    """Atomically claim a pending job; safe across Celery worker processes."""
    result = db.execute(
        update(ProcessingJob)
        .where(
            ProcessingJob.id == job_id,
            ProcessingJob.status == JOB_STATUS_PENDING,
        )
        .values(
            status=JOB_STATUS_PROCESSING,
            started_at=datetime.now(timezone.utc),
            current_stage="claimed",
        )
    )
    if result.rowcount != 1:
        return False
    db.commit()
    return True


def create_or_get_idempotent_job(
    db: Session,
    *,
    user_id: uuid.UUID,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID | None,
    job_type: str,
    max_retries: int,
    idempotency_key: str | None = None,
    initial_stage: str = "pending",
    allow_existing_active: bool = True,
) -> tuple[ProcessingJob, bool]:
    """Create a ProcessingJob or return an existing one for idempotency / duplicate prevention.

    Returns (job, created_new).
    """
    if idempotency_key:
        existing_by_key = db.scalar(
            select(ProcessingJob).where(ProcessingJob.idempotency_key == idempotency_key)
        )
        if existing_by_key is not None and existing_by_key.status != JOB_STATUS_FAILED:
            return existing_by_key, False

    if chapter_id is not None:
        existing_active = db.scalar(
            select(ProcessingJob).where(
                ProcessingJob.chapter_id == chapter_id,
                ProcessingJob.job_type == job_type,
                ProcessingJob.status.in_(ACTIVE_JOB_STATUSES),
            )
        )
    else:
        existing_active = db.scalar(
            select(ProcessingJob).where(
                ProcessingJob.book_id == book_id,
                ProcessingJob.chapter_id.is_(None),
                ProcessingJob.job_type == job_type,
                ProcessingJob.status.in_(ACTIVE_JOB_STATUSES),
            )
        )

    if existing_active is not None:
        if allow_existing_active:
            return existing_active, False
        raise ConflictError(f"A {job_type} job is already active.")

    job = ProcessingJob(
        user_id=user_id,
        book_id=book_id,
        chapter_id=chapter_id,
        idempotency_key=idempotency_key,
        job_type=job_type,
        status=JOB_STATUS_PENDING,
        current_stage=initial_stage,
        retry_count=0,
        max_retries=max_retries,
    )
    db.add(job)
    db.flush()
    return job, True


def plan_chapter_sequence(
    db: Session,
    *,
    book: Book,
    target_chapter: Chapter,
    user_id: uuid.UUID,
    settings: Settings,
    auto_confirm_if_needed: bool = False,
    force_regenerate: bool = False,
    idempotency_key: str | None = None,
) -> tuple[list[ProcessingJob], ProcessingJob | None, ProcessingJob | None]:
    """Schedule missing chapters 1..N in order, plus immediate lesson verification for N if needed.

    Returns:
        (scheduled_chapter_jobs_in_order, job_to_dispatch_now, lesson_job_to_dispatch_now)
    """
    bind = db.get_bind()
    is_sqlite = bind is None or bind.dialect.name == "sqlite"
    lock_ctx = _get_book_plan_lock(book.id) if is_sqlite else nullcontext()

    with lock_ctx:
        if not is_sqlite:
            db.scalar(select(Book).where(Book.id == book.id).with_for_update())

        recover_stale_jobs(
            db,
            book_id=book.id,
            stale_timeout_seconds=settings.celery_job_stale_timeout_seconds,
        )

        chapters = db.scalars(
            select(Chapter)
            .where(
                Chapter.book_id == book.id,
                Chapter.chapter_index <= target_chapter.chapter_index,
            )
            .order_by(Chapter.chapter_index.asc())
        ).all()

        for ch in chapters:
            if not ch.confirmed:
                if auto_confirm_if_needed:
                    ch.confirmed = True
                else:
                    raise ConflictError(
                        "Chapter boundaries must be confirmed before generating an episode."
                    )

        # If opening a later chapter (e.g. Ch 5) first and its verified lessons aren't in DB yet,
        # schedule immediate lesson verification for Ch 5 independent of story sequence.
        lesson_job_to_dispatch: ProcessingJob | None = None
        has_preceding_unresolved = any(
            c.chapter_index < target_chapter.chapter_index and not is_chapter_story_resolved(db, c)
            for c in chapters
        )
        if has_preceding_unresolved:
            existing_verified = db.scalar(
                select(Lesson.id).where(
                    Lesson.chapter_id == target_chapter.id,
                    Lesson.verification_status == "verified",
                )
            )
            if existing_verified is None:
                lesson_job, created_lesson_job = create_or_get_idempotent_job(
                    db,
                    user_id=user_id,
                    book_id=book.id,
                    chapter_id=target_chapter.id,
                    job_type="lesson_verification",
                    max_retries=settings.celery_max_retries,
                    initial_stage="verifying_lessons",
                    allow_existing_active=True,
                )
                if created_lesson_job:
                    lesson_job_to_dispatch = lesson_job

        scheduled_jobs: list[ProcessingJob] = []
        newly_created_ids: set[uuid.UUID] = set()
        any_processing = False
        first_pending_job: ProcessingJob | None = None

        for ch in chapters:
            is_target = ch.id == target_chapter.id
            resolved = is_chapter_story_resolved(db, ch)
            if resolved and not (is_target and force_regenerate):
                continue

            # Check if there's already an active job for this chapter
            existing_active = db.scalar(
                select(ProcessingJob).where(
                    ProcessingJob.chapter_id == ch.id,
                    ProcessingJob.job_type == "chapter_episode_pipeline",
                    ProcessingJob.status.in_(ACTIVE_JOB_STATUSES),
                )
            )
            if existing_active is not None:
                scheduled_jobs.append(existing_active)
                if existing_active.status == JOB_STATUS_PROCESSING:
                    any_processing = True
                elif first_pending_job is None:
                    first_pending_job = existing_active
                continue

            # Create a pending job for this missing chapter
            waiting_on_prev = len(scheduled_jobs) > 0 or any_processing
            key = idempotency_key if is_target else None
            job, created = create_or_get_idempotent_job(
                db,
                user_id=user_id,
                book_id=book.id,
                chapter_id=ch.id,
                job_type="chapter_episode_pipeline",
                max_retries=settings.celery_max_retries,
                idempotency_key=key,
                initial_stage="waiting_for_previous_chapter" if waiting_on_prev else "pending",
                allow_existing_active=True,
            )
            if created:
                newly_created_ids.add(job.id)
                ch.status = "processing"
            scheduled_jobs.append(job)
            if first_pending_job is None and not any_processing:
                first_pending_job = job

        db.commit()
        for j in scheduled_jobs:
            db.refresh(j)
        if lesson_job_to_dispatch is not None:
            db.refresh(lesson_job_to_dispatch)

        dispatch_now = (
            first_pending_job
            if (
                not any_processing
                and first_pending_job is not None
                and first_pending_job.id in newly_created_ids
            )
            else None
        )
        return scheduled_jobs, dispatch_now, lesson_job_to_dispatch


def find_next_chapter_job_to_dispatch(
    db: Session,
    *,
    book_id: uuid.UUID,
    completed_chapter: Chapter,
    completed_status: str,
    user_id: uuid.UUID,
    settings: Settings,
) -> ProcessingJob | None:
    """After a chapter finishes, find the next pending job or auto-prepare N+1 if validated."""
    # First: if there is an existing pending job whose preceding chapters are all resolved, run it.
    pending_jobs = db.scalars(
        select(ProcessingJob)
        .where(
            ProcessingJob.book_id == book_id,
            ProcessingJob.job_type == "chapter_episode_pipeline",
            ProcessingJob.status == JOB_STATUS_PENDING,
        )
        .order_by(ProcessingJob.created_at.asc())
    ).all()

    if pending_jobs:
        chapters_by_id = {
            c.id: c
            for c in db.scalars(
                select(Chapter).where(Chapter.book_id == book_id)
            ).all()
        }
        pending_jobs_sorted = sorted(
            pending_jobs,
            key=lambda j: (
                chapters_by_id[j.chapter_id].chapter_index
                if j.chapter_id in chapters_by_id
                else 999999
            ),
        )
        for pjob in pending_jobs_sorted:
            if pjob.chapter_id and pjob.chapter_id in chapters_by_id:
                ch = chapters_by_id[pjob.chapter_id]
                if get_blocking_preceding_chapter(
                    db, book_id=book_id, chapter_index=ch.chapter_index
                ) is None:
                    return pjob

    # Second: if completed_chapter was validated and auto_prepare_next_chapter is enabled,
    # prepare N+1 if it exists, is confirmed, and hasn't been processed yet.
    if (
        completed_status == JOB_STATUS_COMPLETED
        and settings.auto_prepare_next_chapter
    ):
        next_chapter = db.scalar(
            select(Chapter).where(
                Chapter.book_id == book_id,
                Chapter.chapter_index == completed_chapter.chapter_index + 1,
            )
        )
        if (
            next_chapter is not None
            and next_chapter.confirmed
            and next_chapter.status == "pending"
            and not is_chapter_story_resolved(db, next_chapter)
        ):
            job, created = create_or_get_idempotent_job(
                db,
                user_id=user_id,
                book_id=book_id,
                chapter_id=next_chapter.id,
                job_type="chapter_episode_pipeline",
                max_retries=settings.celery_max_retries,
                initial_stage="pending",
                allow_existing_active=True,
            )
            if created:
                next_chapter.status = "processing"
                db.commit()
                db.refresh(job)
                return job

    return None
