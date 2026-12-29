"""Phase 7 Voice-Based Teach-It-Back API routes."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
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
from app.schemas.voice import VoiceTeachBackResponse
from app.services import voice_service

router = APIRouter(
    prefix="/books/{book_id}/chapters/{chapter_id}/voice-teach-back",
    tags=["voice-teach-back"],
)


@router.post("", response_model=VoiceTeachBackResponse, status_code=status.HTTP_201_CREATED)
async def submit_voice_teach_back(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    audio: UploadFile = File(...),
    duration_seconds: float | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    provider_factory: Callable[[], AIProvider] | None = Depends(get_provider_factory),
) -> VoiceTeachBackResponse:
    """Upload recorded audio, transcribe with Sarvam STT, evaluate against verified lessons, and store history."""
    audio_bytes = await audio.read()
    provider = provider_factory() if provider_factory is not None else None
    return voice_service.submit_voice_teach_back(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        user_id=current_user.id,
        audio_bytes=audio_bytes,
        filename=audio.filename,
        content_type=audio.content_type,
        duration_seconds=duration_seconds,
        settings=settings,
        session_factory=session_factory,
        provider=provider,
    )


@router.get("/history", response_model=list[VoiceTeachBackResponse])
def list_voice_teach_back_history(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[VoiceTeachBackResponse]:
    """List voice teach-back transcript and evaluation history for a chapter."""
    return voice_service.list_voice_history(
        db,
        book_id=book_id,
        chapter_id=chapter_id,
        user_id=current_user.id,
    )


@router.delete("/{attempt_id}/audio", response_model=VoiceTeachBackResponse)
def delete_voice_teach_back_audio(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    attempt_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VoiceTeachBackResponse:
    """Delete retained audio for a voice teach-back attempt while keeping transcript/evaluation."""
    return voice_service.delete_voice_audio(
        db,
        attempt_id=attempt_id,
        book_id=book_id,
        chapter_id=chapter_id,
        user_id=current_user.id,
    )


@router.delete("/{attempt_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_voice_teach_back_attempt(
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    attempt_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a voice teach-back attempt and any associated audio file."""
    voice_service.delete_voice_attempt(
        db,
        attempt_id=attempt_id,
        book_id=book_id,
        chapter_id=chapter_id,
        user_id=current_user.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
