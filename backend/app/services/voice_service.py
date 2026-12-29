"""Service layer for Phase 7 Voice-Based Teach-It-Back."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.services.pipeline_service import PersistentAIGateway
from app.ai.prompts.templates import PromptBundle
from app.ai.providers.base import AIProvider
from app.ai.providers.sarvam import SarvamProvider
from app.ai.schemas.voice import TeachBackEvaluation
from app.core.config import Settings
from app.core.exceptions import ResourceNotFoundError, StorageValidationError
from app.models.book import Lesson
from app.models.voice import VoiceTeachBackAttempt
from app.schemas.voice import VoiceTeachBackResponse
from app.services import chapter_service, stt_service


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _voice_storage_dir(settings: Settings) -> Path:
    path = settings.private_storage_dir / "voice"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save_temp_audio(
    *,
    settings: Settings,
    user_id: uuid.UUID,
    attempt_id: uuid.UUID,
    filename: str | None,
    audio_bytes: bytes,
) -> Path:
    ext = Path(filename or "recording.webm").suffix.lower() or ".webm"
    user_dir = _voice_storage_dir(settings) / str(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)
    dest = user_dir / f"{attempt_id}{ext}"
    dest.write_bytes(audio_bytes)
    return dest


def _safe_delete_file(storage_path: str | None) -> None:
    if not storage_path:
        return
    try:
        path = Path(storage_path)
        if path.exists() and path.is_file():
            path.unlink()
    except OSError:
        pass


def _to_response(attempt: VoiceTeachBackAttempt) -> VoiceTeachBackResponse:
    return VoiceTeachBackResponse(
        id=attempt.id,
        book_id=attempt.book_id,
        chapter_id=attempt.chapter_id,
        transcript=attempt.transcript,
        detected_language=attempt.detected_language,
        duration_seconds=attempt.duration_seconds,
        audio_mime_type=attempt.audio_mime_type,
        audio_size_bytes=attempt.audio_size_bytes,
        audio_retained=bool(attempt.audio_storage_path) and attempt.audio_deleted_at is None,
        audio_deleted_at=attempt.audio_deleted_at,
        audio_retention_expires_at=attempt.audio_retention_expires_at,
        score=attempt.score,
        overall_summary=attempt.overall_summary,
        correctly_explained=list(attempt.correctly_explained or []),
        missing_concepts=list(attempt.missing_concepts or []),
        misunderstandings=list(attempt.misunderstandings or []),
        incorrect_interpretations=list(attempt.incorrect_interpretations or []),
        practical_understanding=attempt.practical_understanding,
        suggestions_for_improvement=list(attempt.suggestions_for_improvement or []),
        recommended_revision=list(attempt.recommended_revision or []),
        created_at=attempt.created_at,
    )


def _load_chapter_lessons(db: Session, chapter_id: uuid.UUID) -> list[Lesson]:
    verified = (
        db.execute(
            select(Lesson)
            .where(Lesson.chapter_id == chapter_id, Lesson.verification_status == "verified")
            .order_by(Lesson.created_at.asc())
        )
        .scalars()
        .all()
    )
    if verified:
        return list(verified)
    all_lessons = (
        db.execute(
            select(Lesson)
            .where(Lesson.chapter_id == chapter_id)
            .order_by(Lesson.created_at.asc())
        )
        .scalars()
        .all()
    )
    return list(all_lessons)


def _build_teach_back_prompts(
    *,
    chapter_title: str,
    lessons: list[Lesson],
    transcript: str,
    detected_language: str | None,
) -> tuple[str, str]:
    lesson_lines: list[str] = []
    for idx, lesson in enumerate(lessons, start=1):
        lesson_lines.append(
            f"{idx}. [{lesson.lesson_code}] {lesson.concept}\n"
            f"   Importance: {lesson.importance}\n"
            f"   Explanation: {lesson.explanation}\n"
            f"   Source quote: {lesson.source_quote}"
        )
    lessons_block = "\n\n".join(lesson_lines)

    system_prompt = (
        "You are an encouraging, rigorous learning coach evaluating a student's spoken "
        "'Teach It Back' explanation against a chapter's verified source lessons.\n"
        "IMPORTANT:\n"
        "- Do NOT require exact reproduction of the author's wording.\n"
        "- Reward clear paraphrasing, personal analogies, and practical examples that preserve the core meaning.\n"
        "- Clearly distinguish between missing concepts (omitted) and actual misunderstandings or incorrect interpretations.\n"
        "- Ground every point strictly in the verified lessons provided.\n"
        "- Return ONLY valid JSON matching the requested schema."
    )

    lang_note = f"\nDetected transcript language: {detected_language}" if detected_language else ""
    user_prompt = (
        f"Chapter: {chapter_title}{lang_note}\n\n"
        f"Verified Source Lessons:\n{lessons_block}\n\n"
        f"Student's Spoken Explanation (transcript):\n\"\"\"\n{transcript}\n\"\"\"\n\n"
        "Evaluate the student's explanation and return a JSON object with exactly these keys:\n"
        "- score: float between 0.0 and 1.0\n"
        "- overall_summary: concise 2-3 sentence summary of how well they taught the chapter\n"
        "- correctly_explained: list of concepts the student explained accurately\n"
        "- missing_concepts: list of verified concepts the student omitted\n"
        "- misunderstandings: list of concepts the student partially misunderstood\n"
        "- incorrect_interpretations: list of statements that contradict the verified lessons\n"
        "- practical_understanding: short assessment of whether they showed practical/applied grasp\n"
        "- suggestions_for_improvement: list of concrete ways to improve their explanation\n"
        "- recommended_revision: list of specific lesson titles/concepts to revise next"
    )
    return system_prompt, user_prompt


def submit_voice_teach_back(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
    audio_bytes: bytes,
    filename: str | None,
    content_type: str | None,
    duration_seconds: float | None,
    settings: Settings,
    session_factory: sessionmaker[Session],
    provider: AIProvider | None = None,
    stt_http_client: httpx.Client | None = None,
) -> VoiceTeachBackResponse:
    """Validate audio, transcribe via Sarvam STT, evaluate against verified lessons, and apply retention policy."""
    book, chapter = chapter_service.get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
    )
    lessons = _load_chapter_lessons(db, chapter.id)
    if not lessons:
        raise StorageValidationError(
            "No verified lessons are available for this chapter yet. Open the chapter first to extract lessons."
        )

    mime_type = stt_service.validate_audio_upload(
        filename=filename,
        content_type=content_type,
        size_bytes=len(audio_bytes),
        duration_seconds=duration_seconds,
        settings=settings,
    )

    attempt_id = uuid.uuid4()
    saved_path = _save_temp_audio(
        settings=settings,
        user_id=user_id,
        attempt_id=attempt_id,
        filename=filename,
        audio_bytes=audio_bytes,
    )

    try:
        stt_result = stt_service.transcribe_audio_sarvam(
            audio_bytes=audio_bytes,
            filename=filename or "recording.webm",
            mime_type=mime_type,
            settings=settings,
            http_client=stt_http_client,
        )
    except Exception:
        _safe_delete_file(str(saved_path))
        raise

    now = _utcnow()
    if settings.voice_audio_retention_hours <= 0:
        _safe_delete_file(str(saved_path))
        stored_path: str | None = None
        deleted_at: datetime | None = now
        expires_at: datetime | None = None
    else:
        stored_path = str(saved_path)
        deleted_at = None
        expires_at = now + timedelta(hours=settings.voice_audio_retention_hours)

    system_prompt, user_prompt = _build_teach_back_prompts(
        chapter_title=chapter.title,
        lessons=lessons,
        transcript=stt_result.transcript,
        detected_language=stt_result.language_code,
    )

    owns_provider = provider is None
    active_provider = provider or SarvamProvider(
        api_key=settings.sarvam_api_key,
        base_url=settings.sarvam_base_url,
        timeout_seconds=settings.ai_timeout_seconds,
    )
    try:
        gateway = PersistentAIGateway(
            settings=settings,
            session_factory=session_factory,
            chapter_id=chapter.id,
            provider=active_provider,
        )
        prompt = PromptBundle(
            operation="voice_teach_back_evaluate",
            prompt_version="1.0",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        result = gateway.generate_structured(
            prompt,
            TeachBackEvaluation,
            book_id=str(book.id),
            user_id=str(user_id),
            temperature=0.2,
            max_tokens=1200,
        )
        evaluation = result.data
    finally:
        if owns_provider and hasattr(active_provider, "close"):
            active_provider.close()

    attempt = VoiceTeachBackAttempt(
        id=attempt_id,
        user_id=user_id,
        book_id=book.id,
        chapter_id=chapter.id,
        transcript=stt_result.transcript,
        detected_language=stt_result.language_code,
        duration_seconds=duration_seconds,
        audio_filename=filename,
        audio_mime_type=mime_type,
        audio_size_bytes=len(audio_bytes),
        audio_storage_path=stored_path,
        audio_deleted_at=deleted_at,
        audio_retention_expires_at=expires_at,
        score=evaluation.score,
        overall_summary=evaluation.overall_summary,
        correctly_explained=list(evaluation.correctly_explained),
        missing_concepts=list(evaluation.missing_concepts),
        misunderstandings=list(evaluation.misunderstandings),
        incorrect_interpretations=list(evaluation.incorrect_interpretations),
        practical_understanding=evaluation.practical_understanding,
        suggestions_for_improvement=list(evaluation.suggestions_for_improvement),
        recommended_revision=list(evaluation.recommended_revision),
        evaluation_details={
            "stt_metadata": stt_result.raw_metadata,
            "lesson_codes": [lesson.lesson_code for lesson in lessons],
        },
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return _to_response(attempt)


def list_voice_history(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[VoiceTeachBackResponse]:
    """List past voice teach-back attempts for the current user and chapter."""
    chapter_service.get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
    )
    attempts = (
        db.execute(
            select(VoiceTeachBackAttempt)
            .where(
                VoiceTeachBackAttempt.user_id == user_id,
                VoiceTeachBackAttempt.book_id == book_id,
                VoiceTeachBackAttempt.chapter_id == chapter_id,
            )
            .order_by(VoiceTeachBackAttempt.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_to_response(item) for item in attempts]


def _get_owned_attempt(
    db: Session,
    *,
    attempt_id: uuid.UUID,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
) -> VoiceTeachBackAttempt:
    attempt = db.execute(
        select(VoiceTeachBackAttempt).where(
            VoiceTeachBackAttempt.id == attempt_id,
            VoiceTeachBackAttempt.user_id == user_id,
            VoiceTeachBackAttempt.book_id == book_id,
            VoiceTeachBackAttempt.chapter_id == chapter_id,
        )
    ).scalar_one_or_none()
    if attempt is None:
        raise ResourceNotFoundError("Voice teach-back attempt not found.")
    return attempt


def delete_voice_audio(
    db: Session,
    *,
    attempt_id: uuid.UUID,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
) -> VoiceTeachBackResponse:
    """Delete any retained audio file for an attempt while keeping transcript and feedback history."""
    attempt = _get_owned_attempt(
        db, attempt_id=attempt_id, book_id=book_id, chapter_id=chapter_id, user_id=user_id
    )
    if attempt.audio_storage_path:
        _safe_delete_file(attempt.audio_storage_path)
        attempt.audio_storage_path = None
        attempt.audio_deleted_at = _utcnow()
        attempt.audio_retention_expires_at = None
        db.commit()
        db.refresh(attempt)
    return _to_response(attempt)


def delete_voice_attempt(
    db: Session,
    *,
    attempt_id: uuid.UUID,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """Permanently delete a voice teach-back attempt and any retained audio file."""
    attempt = _get_owned_attempt(
        db, attempt_id=attempt_id, book_id=book_id, chapter_id=chapter_id, user_id=user_id
    )
    _safe_delete_file(attempt.audio_storage_path)
    db.delete(attempt)
    db.commit()


def purge_expired_voice_audio(db: Session, *, now: datetime | None = None) -> int:
    """Delete retained audio files past their retention expiration timestamp."""
    cutoff = now or _utcnow()
    expired = (
        db.execute(
            select(VoiceTeachBackAttempt).where(
                VoiceTeachBackAttempt.audio_storage_path.is_not(None),
                VoiceTeachBackAttempt.audio_retention_expires_at.is_not(None),
                VoiceTeachBackAttempt.audio_retention_expires_at <= cutoff,
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for attempt in expired:
        _safe_delete_file(attempt.audio_storage_path)
        attempt.audio_storage_path = None
        attempt.audio_deleted_at = cutoff
        attempt.audio_retention_expires_at = None
        count += 1
    if count:
        db.commit()
    return count
