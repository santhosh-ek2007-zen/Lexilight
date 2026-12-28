"""Spaced repetition review and learning progress routes."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.base import AIProvider
from app.api.deps import (
    get_current_user,
    get_provider_factory,
    get_session_factory,
    get_settings,
)
from app.core.config import Settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.learning import (
    ReviewScheduleResponse,
    ReviewSituationResponse,
    ReviewSubmitRequest,
    ReviewSubmitResponse,
)
from app.schemas.progress import LearningProgressResponse
from app.services import learning_engine_service, progress_service

router = APIRouter(tags=["learning"])


@router.get("/reviews", response_model=list[ReviewScheduleResponse])
def list_reviews(
    due_only: bool = Query(default=False),
    book_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ReviewScheduleResponse]:
    """List spaced-repetition review schedules and their history."""
    return learning_engine_service.list_user_reviews(
        db,
        user_id=current_user.id,
        book_id=book_id,
        due_only=due_only,
    )


@router.get("/reviews/{schedule_id}/situation", response_model=ReviewSituationResponse)
def get_review_situation(
    schedule_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    provider_factory: Callable[[], AIProvider] | None = Depends(get_provider_factory),
) -> ReviewSituationResponse:
    """Get or generate a brand-new practical situation for a spaced-repetition review."""
    provider = provider_factory() if provider_factory is not None else None
    return learning_engine_service.get_or_generate_review_situation(
        db,
        schedule_id=schedule_id,
        user_id=current_user.id,
        settings=settings,
        session_factory=session_factory,
        provider=provider,
    )


@router.post("/reviews/{schedule_id}/submit", response_model=ReviewSubmitResponse)
def submit_review(
    schedule_id: uuid.UUID,
    payload: ReviewSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    provider_factory: Callable[[], AIProvider] | None = Depends(get_provider_factory),
) -> ReviewSubmitResponse:
    """Evaluate a review response, persist review history, and advance the schedule."""
    provider = provider_factory() if provider_factory is not None else None
    return learning_engine_service.submit_review_response(
        db,
        schedule_id=schedule_id,
        user_id=current_user.id,
        user_response=payload.user_response,
        rating=payload.rating,
        settings=settings,
        session_factory=session_factory,
        provider=provider,
    )


@router.get("/progress", response_model=LearningProgressResponse)
def get_learning_progress(
    book_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LearningProgressResponse:
    """Return reading completion and demonstrated understanding progress metrics."""
    return progress_service.get_learning_progress(
        db,
        user_id=current_user.id,
        book_id=book_id,
    )
