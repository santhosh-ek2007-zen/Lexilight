"""Reading progress persistence service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.progress import ReadingProgress
from app.schemas.progress import ReadingProgressRequest, ReadingProgressResponse
from app.services.book_service import get_owned_book
from app.services.chapter_service import get_owned_chapter


def upsert_reading_progress(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: ReadingProgressRequest,
) -> ReadingProgressResponse:
    """Create or update reading progress for a user's chapter."""
    book, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    now = datetime.now(timezone.utc)

    record = db.scalar(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user_id,
            ReadingProgress.chapter_id == chapter.id,
        )
    )
    if record is None:
        record = ReadingProgress(
            user_id=user_id,
            book_id=book.id,
            chapter_id=chapter.id,
            mode=payload.mode,
            scroll_position=payload.scroll_position,
            completed=payload.completed,
            last_read_at=now,
        )
        db.add(record)
    else:
        record.mode = payload.mode
        record.scroll_position = payload.scroll_position
        record.completed = payload.completed
        record.last_read_at = now

    db.commit()
    db.refresh(record)
    return ReadingProgressResponse(
        id=record.id,
        book_id=record.book_id,
        chapter_id=record.chapter_id,
        mode=record.mode,
        scroll_position=record.scroll_position,
        completed=record.completed,
        last_read_at=record.last_read_at,
    )


def get_book_reading_progress(
    db: Session, *, book_id: uuid.UUID, user_id: uuid.UUID
) -> list[ReadingProgressResponse]:
    """List all chapter reading progress records for a user's book."""
    book = get_owned_book(db, book_id=book_id, user_id=user_id)
    rows = db.scalars(
        select(ReadingProgress)
        .where(
            ReadingProgress.user_id == user_id,
            ReadingProgress.book_id == book.id,
        )
        .order_by(ReadingProgress.last_read_at.desc())
    ).all()
    return [
        ReadingProgressResponse(
            id=r.id,
            book_id=r.book_id,
            chapter_id=r.chapter_id,
            mode=r.mode,
            scroll_position=r.scroll_position,
            completed=r.completed,
            last_read_at=r.last_read_at,
        )
        for r in rows
    ]
