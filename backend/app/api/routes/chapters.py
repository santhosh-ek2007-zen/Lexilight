"""Chapter, episode generation, fallback, learning pack, and reading progress routes."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.base import AIProvider
from app.api.deps import (
    get_current_user,
    get_provider_factory,
    get_session_factory,
    get_settings,
    get_storage,
)
from app.core.config import Settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.chapter import (
    ChapterResponse,
    ConfirmChaptersRequest,
    GenerateEpisodeRequest,
)
from app.schemas.episode import (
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
)
from app.schemas.progress import ReadingProgressRequest, ReadingProgressResponse
from app.services import (
    chapter_service,
    episode_service,
    pipeline_service,
    progress_service,
)
from app.storage.local import PrivateLocalStorage

router = APIRouter(prefix="/books/{book_id}/chapters", tags=["chapters"])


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
    background_tasks: BackgroundTasks,
    payload: GenerateEpisodeRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
    storage: PrivateLocalStorage = Depends(get_storage),
    provider_factory: Callable[[], AIProvider] | None = Depends(get_provider_factory),
) -> ProcessingJobResponse:
    """Queue chapter episode generation via FastAPI BackgroundTasks.

    Note: FastAPI BackgroundTasks runs in-process and is NOT durable across server restarts.
    """
    book, chapter = chapter_service.get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=current_user.id
    )
    job = episode_service.create_episode_job(
        db,
        book=book,
        chapter=chapter,
        user_id=current_user.id,
        auto_confirm_if_needed=bool(payload and payload.auto_confirm_if_needed),
    )

    background_tasks.add_task(
        pipeline_service.execute_chapter_pipeline_job,
        job_id=job.id,
        session_factory=session_factory,
        settings=settings,
        storage=storage,
        provider_factory=provider_factory,
    )
    return episode_service.get_job_owned(db, job_id=job.id, user_id=current_user.id)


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
) -> RecallAttemptResponse:
    return episode_service.submit_recall_attempt(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        question_id=question_id,
        user_id=current_user.id,
        user_answer=payload.user_answer,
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
) -> CaseResponseItem:
    return episode_service.submit_case_response(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        case_study_id=case_study_id,
        user_id=current_user.id,
        user_response=payload.user_response,
    )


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
