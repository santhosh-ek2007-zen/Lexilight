"""Chapter, episode generation, fallback, learning pack, and reading progress routes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
import uuid
from fastapi import APIRouter, Depends, Header, HTTPException, status
from kombu.exceptions import OperationalError as CeleryBrokerError
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.base import AIProvider
from app.api.deps import (
    get_current_user,
    get_provider_factory,
    get_redis_client_dep,
    get_session_factory,
    get_settings,
)
from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.db.session import get_db
from app.models.user import User
from app.schemas.chapter import (
    ChapterResponse,
    ConfirmChaptersRequest,
    GenerateEpisodeRequest,
    OpenChapterRequest,
)
from app.schemas.episode import (
    ChapterOpenResponse,
    ChapterReaderResponse,
    StoryEpisodeResponse,
    VerifiedLessonFallbackResponse,
)
from app.schemas.job import ProcessingJobResponse
from app.schemas.learning import (
    CaseResponseItem,
    CaseResponseRequest,
    LearningPackResponse,
    RecallAttemptRequest,
    RecallAttemptResponse,
    ReviewScheduleResponse,
    VocabularyLookupRequest,
    VocabularyLookupResponse,
)
from app.schemas.progress import ReadingProgressRequest, ReadingProgressResponse
from app.services import (
    chapter_service,
    episode_service,
    learning_engine_service,
    progress_service,
    vocabulary_service,
)
from app.services.sequencing_service import (
    ACTIVE_JOB_STATUSES,
    plan_chapter_sequence,
)
from app.worker.tasks import process_chapter_task, verify_lessons_task

router = APIRouter(prefix="/books/{book_id}/chapters", tags=["chapters"])


def _dispatch_celery_task(task: Any, *args: str) -> None:
    """Publish a task without allowing a down broker to make the API hang."""
    try:
        task.delay(*args)
    except CeleryBrokerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Background worker unavailable. Start Redis and Celery, then retry.",
        ) from exc


@router.get("", response_model=list[ChapterResponse])
def list_chapters(
    book_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChapterResponse]:
    return chapter_service.list_chapters(db, book_id=book_id, user_id=current_user.id)


@router.put("/confirm", response_model=list[ChapterResponse])
def confirm_or_edit_chapters(
    book_id: uuid.UUID,
    payload: ConfirmChaptersRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChapterResponse]:
    return chapter_service.confirm_or_edit_chapters(
        db,
        book_id=book_id,
        user_id=current_user.id,
        edits=payload.edits,
        confirm_all=payload.confirm_all,
    )


@router.post(
    "/{chapter_id}/generate",
    response_model=ProcessingJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_episode_generation(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    payload: GenerateEpisodeRequest | None = None,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProcessingJobResponse:
    """Queue chapter episode generation (and any missing preceding chapters) via Celery."""
    book, chapter = chapter_service.get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )
    resolved_key = (
        payload.idempotency_key if payload and payload.idempotency_key else idempotency_key_header
    )
    if resolved_key is None and chapter.status == "processing":
        from sqlalchemy import select
        from app.models.progress import ProcessingJob

        existing = db.scalar(
            select(ProcessingJob).where(
                ProcessingJob.chapter_id == chapter.id,
                ProcessingJob.job_type == "chapter_episode_pipeline",
                ProcessingJob.status.in_(ACTIVE_JOB_STATUSES),
            )
        )
        if existing is not None:
            raise ConflictError("An episode generation job is already running for this chapter.")

    scheduled_jobs, dispatch_job, lesson_job = plan_chapter_sequence(
        db,
        book=book,
        target_chapter=chapter,
        user_id=current_user.id,
        settings=settings,
        auto_confirm_if_needed=bool(payload and payload.auto_confirm_if_needed),
        force_regenerate=True,
        idempotency_key=resolved_key,
    )
    if lesson_job is not None:
        _dispatch_celery_task(verify_lessons_task, str(lesson_job.id), str(chapter.id))
    if dispatch_job is not None:
        _dispatch_celery_task(process_chapter_task, str(dispatch_job.id))

    target_job = next(
        (j for j in scheduled_jobs if j.chapter_id == chapter.id),
        dispatch_job,
    )
    if target_job is None:
        return episode_service.get_latest_chapter_job(
            db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
        )
    return episode_service.get_job_owned(db, job_id=target_job.id, user_id=current_user.id)


@router.post("/{chapter_id}/open", response_model=ChapterOpenResponse)
def open_chapter(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    payload: OpenChapterRequest | None = None,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ChapterOpenResponse:
    """Open chapter N: return verified lessons immediately and schedule missing 1..N in order."""
    book, chapter = chapter_service.get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )
    resolved_key = (
        payload.idempotency_key if payload and payload.idempotency_key else idempotency_key_header
    )
    response, dispatch_job_id, lesson_job_id = episode_service.open_chapter_and_schedule(
        db,
        book=book,
        chapter=chapter,
        user_id=current_user.id,
        settings=settings,
        auto_confirm_if_needed=bool(payload and payload.auto_confirm_if_needed),
        force_regenerate=bool(payload and payload.force_regenerate),
        idempotency_key=resolved_key,
    )
    if lesson_job_id is not None:
        _dispatch_celery_task(verify_lessons_task, str(lesson_job_id), str(chapter.id))
    if dispatch_job_id is not None:
        _dispatch_celery_task(process_chapter_task, str(dispatch_job_id))
    return response


@router.get("/{chapter_id}/status", response_model=ProcessingJobResponse)
def get_chapter_processing_status(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProcessingJobResponse:
    return episode_service.get_latest_chapter_job(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )


@router.get("/{chapter_id}/episode", response_model=StoryEpisodeResponse)
def get_validated_episode(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StoryEpisodeResponse:
    return episode_service.get_validated_episode(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )


@router.get("/{chapter_id}/fallback", response_model=VerifiedLessonFallbackResponse)
def get_verified_lesson_fallback(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerifiedLessonFallbackResponse:
    return episode_service.get_verified_lesson_fallback(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )


@router.get("/{chapter_id}/learning", response_model=LearningPackResponse)
def get_learning_pack(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LearningPackResponse:
    return episode_service.get_learning_pack(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )


@router.get("/{chapter_id}/reader", response_model=ChapterReaderResponse)
def get_chapter_reader(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChapterReaderResponse:
    return episode_service.get_chapter_reader_payload(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )


@router.post(
    "/{chapter_id}/vocabulary",
    response_model=VocabularyLookupResponse,
)
def lookup_contextual_vocabulary(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    payload: VocabularyLookupRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    provider_factory: Callable[[], AIProvider] | None = Depends(get_provider_factory),
    redis_client: Any | None = Depends(get_redis_client_dep),
) -> VocabularyLookupResponse:
    """Explain a selected word in its exact paragraph context using Sarvam + Redis cache."""
    provider = provider_factory() if provider_factory is not None else None
    return vocabulary_service.lookup_contextual_vocabulary(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        user_id=current_user.id,
        word=payload.word,
        paragraph=payload.paragraph,
        word_position=payload.word_position,
        settings=settings,
        session_factory=session_factory,
        redis_client=redis_client,
        provider=provider,
    )


@router.post(
    "/{chapter_id}/recall/{question_id}/attempt",
    response_model=RecallAttemptResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_recall_attempt(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    question_id: uuid.UUID,
    payload: RecallAttemptRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    provider_factory: Callable[[], AIProvider] | None = Depends(get_provider_factory),
) -> RecallAttemptResponse:
    provider = provider_factory() if provider_factory is not None else None
    return learning_engine_service.evaluate_and_record_recall_attempt(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        question_id=question_id,
        user_id=current_user.id,
        user_answer=payload.user_answer,
        settings=settings,
        session_factory=session_factory,
        provider=provider,
    )


@router.post(
    "/{chapter_id}/case-study/{case_study_id}/respond",
    response_model=CaseResponseItem,
    status_code=status.HTTP_201_CREATED,
)
def submit_case_response(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    case_study_id: uuid.UUID,
    payload: CaseResponseRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    provider_factory: Callable[[], AIProvider] | None = Depends(get_provider_factory),
) -> CaseResponseItem:
    provider = provider_factory() if provider_factory is not None else None
    return learning_engine_service.evaluate_and_record_case_response(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        case_study_id=case_study_id,
        user_id=current_user.id,
        user_response=payload.user_response,
        settings=settings,
        session_factory=session_factory,
        provider=provider,
    )


@router.post(
    "/{chapter_id}/reviews/schedule",
    response_model=ReviewScheduleResponse,
    status_code=status.HTTP_201_CREATED,
)
def schedule_chapter_review(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewScheduleResponse:
    """Create the initial Day 1 spaced-repetition review schedule for a chapter."""
    book, chapter = chapter_service.get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )
    schedule = learning_engine_service.ensure_review_schedule(
        db,
        user_id=current_user.id,
        book_id=book.id,
        chapter_id=chapter.id,
    )
    return learning_engine_service._schedule_to_response(db, schedule)


@router.put("/{chapter_id}/progress", response_model=ReadingProgressResponse)
def save_reading_progress(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    payload: ReadingProgressRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReadingProgressResponse:
    return progress_service.upsert_reading_progress(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        user_id=current_user.id,
        payload=payload,
    )
