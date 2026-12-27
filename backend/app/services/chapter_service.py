"""Chapter listing, ownership verification, and boundary confirmation/editing service."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, OwnershipError, ResourceNotFoundError
from app.models.book import Book, Chapter
from app.pipelines.chapter_detection import ChapterBoundary, apply_manual_boundary_edits
from app.pipelines.pdf_extraction import ExtractedBook, ExtractedPage
from app.schemas.chapter import ChapterBoundaryEditItem, ChapterResponse
from app.services.book_service import _chapter_to_response, get_owned_book


def get_owned_chapter(
    db: Session, *, book_id: uuid.UUID, chapter_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[Book, Chapter]:
    """Fetch a chapter and verify that its parent book belongs to user_id."""
    book = get_owned_book(db, book_id=book_id, user_id=user_id)
    chapter = db.scalar(select(Chapter).where(Chapter.id == chapter_id))
    if chapter is None or chapter.book_id != book.id:
        raise ResourceNotFoundError(f"Chapter {chapter_id} not found for book {book_id}.")
    if book.user_id != user_id:
        raise OwnershipError("You do not have permission to access this chapter.")
    return book, chapter


def list_chapters(db: Session, *, book_id: uuid.UUID, user_id: uuid.UUID) -> list[ChapterResponse]:
    """List chapters for an owned book sorted by chapter_index."""
    book = get_owned_book(db, book_id=book_id, user_id=user_id)
    chapters = db.scalars(
        select(Chapter).where(Chapter.book_id == book.id).order_by(Chapter.chapter_index)
    ).all()
    return [_chapter_to_response(db, ch) for ch in chapters]


def _book_stub_for_boundary_validation(book: Book) -> ExtractedBook:
    """Construct a lightweight ExtractedBook matching book.total_pages for Phase 1 boundary checks."""
    pages = [
        ExtractedPage(
            page_number=idx,
            text=f"Page {idx}",
            raw_text=f"Page {idx}",
            is_empty=False,
            char_count=6,
            extractor_used="none",
        )
        for idx in range(1, book.total_pages + 1)
    ]
    return ExtractedBook(
        source_path=book.storage_key,
        title=book.title,
        author=book.author,
        total_pages=book.total_pages,
        empty_pages=list(book.empty_pages or []),
        pages=pages,
    )


def confirm_or_edit_chapters(
    db: Session,
    *,
    book_id: uuid.UUID,
    user_id: uuid.UUID,
    edits: list[ChapterBoundaryEditItem],
    confirm_all: bool = True,
) -> list[ChapterResponse]:
    """Apply manual boundary edits using Phase 1's validator and persist confirmed chapters."""
    book = get_owned_book(db, book_id=book_id, user_id=user_id)
    existing = db.scalars(
        select(Chapter).where(Chapter.book_id == book.id).order_by(Chapter.chapter_index)
    ).all()

    if any(ch.status == "processing" for ch in existing):
        raise ConflictError("Cannot edit chapter boundaries while a chapter is processing.")

    current_boundaries = [
        ChapterBoundary(
            chapter_index=ch.chapter_index,
            title=ch.title,
            start_page=ch.start_page,
            end_page=ch.end_page,
            confidence=ch.confidence if ch.confidence in ("high", "medium", "low") else "high",
            detection_source=(
                ch.detection_source
                if ch.detection_source in ("heading_pattern", "fallback_full_book", "manual")
                else "manual"
            ),
            confirmed=ch.confirmed,
        )
        for ch in existing
    ]

    raw_edits: list[dict] = []
    removed_indices: set[int] = set()
    for item in edits:
        payload = item.model_dump(exclude_none=True)
        if item.action == "remove" and item.chapter_index is not None:
            removed_indices.add(item.chapter_index)
        raw_edits.append(payload)

    stub_book = _book_stub_for_boundary_validation(book)
    validated = apply_manual_boundary_edits(
        stub_book,
        current_boundaries,
        edits=raw_edits,
        confirm_all=confirm_all,
    )

    existing_by_index = {ch.chapter_index: ch for ch in existing}
    # Map updated/unchanged chapters back to existing DB rows by (start_page, end_page, title)
    # or chapter_index when not removed, so untouched chapters preserve their IDs and episodes.
    for idx in removed_indices:
        row = existing_by_index.pop(idx, None)
        if row is not None:
            db.delete(row)
    db.flush()

    # Temporarily shift remaining chapter_index values negative to avoid unique collisions during renumbering.
    remaining_rows = list(existing_by_index.values())
    for offset, row in enumerate(remaining_rows, start=1):
        row.chapter_index = -offset
    db.flush()

    # Match remaining rows heuristically: exact span match first, otherwise consume remaining rows in order.
    available = list(remaining_rows)
    for boundary in validated:
        matched: Chapter | None = None
        for candidate in available:
            if candidate.start_page == boundary.start_page and candidate.end_page == boundary.end_page:
                matched = candidate
                break
        if matched is None and boundary.detection_source == "manual" and not any(
            e.get("action") == "add" and e.get("start_page") == boundary.start_page for e in raw_edits
        ):
            for candidate in available:
                matched = candidate
                break

        if matched is not None:
            available.remove(matched)
            span_changed = (
                matched.start_page != boundary.start_page
                or matched.end_page != boundary.end_page
            )
            matched.chapter_index = boundary.chapter_index
            matched.title = boundary.title
            matched.start_page = boundary.start_page
            matched.end_page = boundary.end_page
            matched.confidence = boundary.confidence
            matched.detection_source = boundary.detection_source
            matched.confirmed = boundary.confirmed
            if span_changed:
                matched.status = "pending"
        else:
            db.add(
                Chapter(
                    book_id=book.id,
                    chapter_index=boundary.chapter_index,
                    title=boundary.title,
                    start_page=boundary.start_page,
                    end_page=boundary.end_page,
                    confidence=boundary.confidence,
                    detection_source=boundary.detection_source,
                    confirmed=boundary.confirmed,
                    status="pending",
                )
            )

    for leftover in available:
        db.delete(leftover)

    if all(b.confirmed for b in validated) and book.status == "uploaded":
        book.status = "chapters_confirmed"

    db.commit()
    return list_chapters(db, book_id=book.id, user_id=user_id)
