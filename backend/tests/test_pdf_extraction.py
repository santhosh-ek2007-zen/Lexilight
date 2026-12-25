"""Tests for PDF extraction, page preservation, empty pages, and error handling."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.exceptions import PDFExtractionError
from app.pipelines.pdf_extraction import extract_pdf, preserve_paragraphs
from tests.conftest import create_pdf_from_pages


def test_extract_pdf_preserves_pages_empty_pages_and_paragraphs(sample_book_pdf: Path) -> None:
    book = extract_pdf(sample_book_pdf)

    assert book.total_pages == 6
    assert book.empty_pages == [3]
    assert book.get_page(1).page_number == 1
    assert book.get_page(3).is_empty is True
    assert "Tiny daily improvements" in book.get_page(2).text
    assert "\n\n" in book.get_page(2).text

    tagged = book.format_pages_for_prompt(2, 4)
    assert "[Page 2]" in tagged
    assert "[Page 3]\n[EMPTY PAGE]" in tagged
    assert "[Page 4]" in tagged


def test_preserve_paragraphs_dehyphenates_and_keeps_breaks() -> None:
    raw = "Chapter 1\n\nSuccess requires con-\nsistent effort.\n\nSecond paragraph."
    cleaned = preserve_paragraphs(raw)
    assert "consistent effort." in cleaned
    assert cleaned.count("\n\n") == 2


def test_extract_pdf_handles_missing_and_malformed_files(tmp_path: Path) -> None:
    with pytest.raises(PDFExtractionError, match="not found"):
        extract_pdf(tmp_path / "does_not_exist.pdf")

    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"Not a real PDF file at all")
    with pytest.raises(PDFExtractionError, match="malformed"):
        extract_pdf(bad_pdf)


def test_extract_pdf_rejects_all_empty_pdf(tmp_path: Path) -> None:
    empty_pdf = create_pdf_from_pages(tmp_path / "blank.pdf", [[], []])
    with pytest.raises(PDFExtractionError, match="empty"):
        extract_pdf(empty_pdf)


def test_extract_pdf_falls_back_to_pypdf_when_pdfplumber_fails_on_page(sample_book_pdf: Path) -> None:
    with patch("pdfplumber.page.Page.extract_text", side_effect=RuntimeError("layout parse error")):
        book = extract_pdf(sample_book_pdf)

    assert book.total_pages == 6
    assert book.get_page(2).extractor_used == "pypdf"
    assert "Tiny daily improvements" in book.get_page(2).text
