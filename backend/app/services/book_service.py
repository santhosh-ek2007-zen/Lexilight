"""Book upload, listing, detail retrieval, and deletion service."""

from __future__ import annotations

import uuid
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.schemas.story import DynamicStoryState
from app.core.config import Settings
from app.core.exceptions import ConflictError, OwnershipError, ResourceNotFoundError
from app.models.book import Book, Chapter
from app.models.progress import ProcessingJob
from app.models.story import StoryBible, StoryEpisode, StoryState
from app.models.user import User
from app.pipelines.chapter_detection import detect_chapters
from app.pipelines.story_bible import default_story_canon
from app.schemas.book import BookDetailResponse, BookSummaryResponse, StoryBibleSummary
from app.schemas.chapter import ChapterResponse
from app.services.budget_service import get_book_spend_usd, get_effective_book_limit
from app.storage.local import PrivateLocalStorage


def get_owned_book(db: Session, *, book_id: uuid.UUID, user_id: uuid.UUID) -> Book:
    """Fetch a book and enforce strict user ownership."""
    book = db.scalar(select(Book).where(Book.id == book_id))
    if book is None:
        raise ResourceNotFoundError(f"Book {book_id} not found.")
    if book.user_id != user_id:
        raise OwnershipError("You do not have permission to access this book.")
    return book


def upload_book(
    db: Session,
    *,
    user: User,
    file_stream: BinaryIO,
    filename: str | None,
    content_type: str | None,
    title_override: str | None,
    storage: PrivateLocalStorage,
    settings: Settings,
) -> BookDetailResponse:
    """Validate and store PDF privately, detect chapters, and initialize StoryBible."""
    stored = storage.validate_and_store_pdf(
        file_stream=file_stream,
        filename=filename,
        content_type=content_type,
        user_id=user.id,
    )
    try:
        extracted = stored.extracted_book
        resolved_title = (title_override or "").strip() or extracted.title
        detected = detect_chapters(extracted)

        book = Book(
            user_id=user.id,
            title=resolved_title,
            author=extracted.author,
            original_filename=stored.original_filename,
            storage_key=stored.storage_key,
            file_size_bytes=stored.file_size_bytes,
            file_sha256=stored.file_sha256,
            total_pages=extracted.total_pages,
            empty_pages=extracted.empty_pages,
            spending_limit_usd=settings.book_spending_limit_usd,
            status="uploaded",
        )
        db.add(book)
        db.flush()

        for ch in detected:
            db.add(
                Chapter(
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
            )

        canon = default_story_canon(resolved_title)
        bible = StoryBible(
            book_id=book.id,
            canon_id=canon.bible_id,
            title=canon.title,
            canon_data=canon.model_dump(),
        )
        db.add(bible)
        db.flush()

        initial_state = DynamicStoryState()
        db.add(
            StoryState(
                story_bible_id=bible.id,
                book_id=book.id,
                version=initial_state.version,
                last_validated_episode_id=None,
                last_validated_chapter_index=None,
                state_data=initial_state.model_dump(),
            )
        )

        db.commit()
    except Exception:
        db.rollback()
        storage.delete_file(stored.storage_key)
        raise

    return get_book_detail(db, book_id=book.id, user_id=user.id, settings=settings)


def _chapter_to_response(db: Session, ch: Chapter) -> ChapterResponse:
    has_validated = (
        db.scalar(
            select(func.count(StoryEpisode.id)).where(
                StoryEpisode.chapter_id == ch.id,
                StoryEpisode.status == "validated",
            )
        )
        or 0
    ) > 0
    has_fallback = (
        db.scalar(
            select(func.count(StoryEpisode.id)).where(
                StoryEpisode.chapter_id == ch.id,
                StoryEpisode.status == "needs_human_review",
            )
        )
        or 0
    ) > 0
    return ChapterResponse(
        id=ch.id,
        book_id=ch.book_id,
        chapter_index=ch.chapter_index,
        title=ch.title,
        start_page=ch.start_page,
        end_page=ch.end_page,
        confidence=ch.confidence,
        detection_source=ch.detection_source,
        confirmed=ch.confirmed,
        status=ch.status,
        has_validated_episode=has_validated,
        has_fallback=has_fallback,
        updated_at=ch.updated_at,
    )


def _book_to_summary(db: Session, book: Book, settings: Settings) -> BookSummaryResponse:
    chapters = db.scalars(
        select(Chapter).where(Chapter.book_id == book.id).order_by(Chapter.chapter_index)
    ).all()
    confirmed_count = sum(1 for c in chapters if c.confirmed)
    return BookSummaryResponse(
        id=book.id,
        title=book.title,
        author=book.author,
        original_filename=book.original_filename,
        file_size_bytes=book.file_size_bytes,
        total_pages=book.total_pages,
        empty_pages=list(book.empty_pages or []),
        status=book.status,
        chapter_count=len(chapters),
        confirmed_chapters=confirmed_count,
        spending_limit_usd=get_effective_book_limit(db, book.id, settings),
        current_spend_usd=round(get_book_spend_usd(db, book.id), 6),
        created_at=book.created_at,
        updated_at=book.updated_at,
    )


def list_books(db: Session, *, user_id: uuid.UUID, settings: Settings) -> list[BookSummaryResponse]:
    """List all books owned by the authenticated user."""
    books = db.scalars(
        select(Book).where(Book.user_id == user_id).order_by(Book.created_at.desc())
    ).all()
    return [_book_to_summary(db, book, settings) for book in books]


def get_book_detail(
    db: Session, *, book_id: uuid.UUID, user_id: uuid.UUID, settings: Settings
) -> BookDetailResponse:
    """Return full book details including chapters and StoryBible state."""
    book = get_owned_book(db, book_id=book_id, user_id=user_id)
    summary = _book_to_summary(db, book, settings)
    chapters = db.scalars(
        select(Chapter).where(Chapter.book_id == book.id).order_by(Chapter.chapter_index)
    ).all()
    bible = db.scalar(select(StoryBible).where(StoryBible.book_id == book.id))
    bible_summary: StoryBibleSummary | None = None
    if bible is not None:
        latest_state = db.scalar(
            select(StoryState)
            .where(StoryState.story_bible_id == bible.id)
            .order_by(StoryState.version.desc())
            .limit(1)
        )
        bible_summary = StoryBibleSummary(
            id=bible.id,
            canon_id=bible.canon_id,
            title=bible.title,
            current_state_version=latest_state.version if latest_state else 0,
            current_plot_position=(
                latest_state.state_data.get("current_plot_position", "Opening")
                if latest_state
                else "Opening"
            ),
        )

    return BookDetailResponse(
        **summary.model_dump(),
        chapters=[_chapter_to_response(db, ch) for ch in chapters],
        story_bible=bible_summary,
    )


def delete_book(
    db: Session,
    *,
    book_id: uuid.UUID,
    user_id: uuid.UUID,
    storage: PrivateLocalStorage,
) -> None:
    """Delete a user's book, revoke any active Celery tasks, cascade child records, and clean up PDF storage."""
    book = get_owned_book(db, book_id=book_id, user_id=user_id)

    active_task_ids = [
        task_id
        for task_id in db.scalars(
            select(ProcessingJob.celery_task_id).where(
                ProcessingJob.book_id == book.id,
                ProcessingJob.status.in_(["pending", "processing", "queued", "running"]),
                ProcessingJob.celery_task_id.is_not(None),
            )
        ).all()
        if task_id
    ]
    if active_task_ids:
        try:
            from app.worker.celery_app import celery_app

            for task_id in active_task_ids:
                celery_app.control.revoke(task_id, terminate=True)
        except Exception:
            # Best-effort revocation; book deletion should still proceed.
            pass

    storage_key = book.storage_key
    db.delete(book)
    db.commit()
    storage.delete_file(storage_key)
