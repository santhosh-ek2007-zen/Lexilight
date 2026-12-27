"""Tests for chapter detection, inconsistent formats, TOC filtering, and manual edits."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import ChapterDetectionError
from app.pipelines.chapter_detection import (
    apply_manual_boundary_edits,
    detect_chapters,
    extract_chapter_content,
)
from app.pipelines.pdf_extraction import extract_pdf
from tests.conftest import create_pdf_from_pages


def test_detect_chapters_skips_toc_and_detects_boundaries(sample_book_pdf: Path) -> None:
    book = extract_pdf(sample_book_pdf)
    chapters = detect_chapters(book)

    assert len(chapters) == 2
    assert chapters[0].chapter_index == 1
    assert "Small Habits Compound" in chapters[0].title
    assert chapters[0].start_page == 2
    assert chapters[0].end_page == 4

    assert chapters[1].chapter_index == 2
    assert "Designing Your Environment" in chapters[1].title
    assert chapters[1].start_page == 5
    assert chapters[1].end_page == 6


def test_detect_chapters_handles_inconsistent_heading_formats(tmp_path: Path) -> None:
    pdf_path = create_pdf_from_pages(
        tmp_path / "mixed_headings.pdf",
        [
            ["LESSON ONE", "Start Before You Feel Ready", "Body text of lesson one."],
            ["2. The Feedback Loop", "Notice what triggers your attention."],
            ["PART III - Sustaining Momentum", "Keep going through plateaus."],
        ],
    )
    book = extract_pdf(pdf_path)
    chapters = detect_chapters(book)

    assert len(chapters) == 3
    assert chapters[0].start_page == 1 and chapters[0].end_page == 1
    assert chapters[1].start_page == 2 and chapters[1].end_page == 2
    assert chapters[2].start_page == 3 and chapters[2].end_page == 3


def test_detect_chapters_fallback_when_no_headings(tmp_path: Path) -> None:
    pdf_path = create_pdf_from_pages(
        tmp_path / "no_headings.pdf",
        [
            ["Just a plain essay page with no chapter heading at all."],
            ["And a second page continuing the same reflection."],
        ],
    )
    book = extract_pdf(pdf_path)
    chapters = detect_chapters(book)

    assert len(chapters) == 1
    assert chapters[0].detection_source == "fallback_full_book"
    assert chapters[0].confidence == "low"
    assert chapters[0].start_page == 1 and chapters[0].end_page == 2


def test_manual_boundary_edits_and_validation(sample_book_pdf: Path) -> None:
    book = extract_pdf(sample_book_pdf)
    detected = detect_chapters(book)

    edited = apply_manual_boundary_edits(
        book,
        detected,
        edits=[
            {"action": "update", "chapter_index": 1, "title": "Ch 1 Edited", "start_page": 2, "end_page": 3},
            {"action": "update", "chapter_index": 2, "start_page": 4, "end_page": 6},
        ],
        confirm_all=True,
    )
    assert edited[0].title == "Ch 1 Edited"
    assert edited[0].end_page == 3
    assert edited[1].start_page == 4
    assert all(ch.confirmed for ch in edited)

    content = extract_chapter_content(book, edited[1])
    assert "[Page 4]" in content.page_tagged_text
    assert "[Page 6]" in content.page_tagged_text

    # Overlapping boundary edit must fail
    with pytest.raises(ChapterDetectionError, match="overlaps"):
        apply_manual_boundary_edits(
            book,
            detected,
            edits=[{"action": "update", "chapter_index": 1, "end_page": 5}],
        )

    # Out-of-bounds page edit must fail
    with pytest.raises(ChapterDetectionError, match="exceed book range"):
        apply_manual_boundary_edits(
            book,
            detected,
            edits=[{"action": "update", "chapter_index": 2, "end_page": 99}],
        )


def test_detect_chapters_collapses_running_headers(tmp_path: Path) -> None:
    pdf_path = create_pdf_from_pages(
        tmp_path / "running_headers.pdf",
        [
            ["Chapter 1: Foundations", "Opening paragraph on page 1."],
            ["CHAPTER 1", "Continuation on page 2."],
            ["chapter 1: Foundations", "Continuation on page 3."],
            ["Chapter 2: Execution", "Opening paragraph on page 4."],
            ["Chapter 2", "Continuation on page 5."],
        ],
    )
    book = extract_pdf(pdf_path)
    chapters = detect_chapters(book)

    assert [(c.start_page, c.end_page) for c in chapters] == [(1, 3), (4, 5)]
    assert len(chapters) == 2

