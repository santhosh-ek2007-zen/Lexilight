"""PDF text extraction preserving page numbers and paragraph boundaries."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import pdfplumber
from pydantic import BaseModel, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.exceptions import PDFExtractionError
from app.core.logging import get_logger

_LOGGER = get_logger("pipelines.pdf_extraction")


class ExtractedPage(BaseModel):
    """Single extracted PDF page with 1-indexed page reference."""

    page_number: int = Field(..., ge=1)
    text: str
    raw_text: str
    is_empty: bool
    char_count: int = Field(..., ge=0)
    extractor_used: Literal["pdfplumber", "pypdf", "none"]


class ExtractedBook(BaseModel):
    """Structured page-by-page representation of an extracted PDF book."""

    source_path: str
    title: str
    author: str
    total_pages: int = Field(..., ge=1)
    empty_pages: list[int] = Field(default_factory=list)
    pages: list[ExtractedPage]

    def get_page(self, page_number: int) -> ExtractedPage:
        """Return a specific 1-indexed page or raise PDFExtractionError."""
        if page_number < 1 or page_number > self.total_pages:
            raise PDFExtractionError(
                f"Page {page_number} out of bounds (1..{self.total_pages})."
            )
        return self.pages[page_number - 1]

    def get_pages_range(self, start_page: int, end_page: int) -> list[ExtractedPage]:
        """Return an inclusive 1-indexed slice of pages."""
        if start_page < 1 or end_page > self.total_pages or start_page > end_page:
            raise PDFExtractionError(
                f"Invalid page range {start_page}..{end_page} for {self.total_pages}-page PDF."
            )
        return self.pages[start_page - 1 : end_page]

    def format_pages_for_prompt(self, start_page: int, end_page: int) -> str:
        """Format pages with explicit [Page N] anchors so references are never lost."""
        blocks: list[str] = []
        for page in self.get_pages_range(start_page, end_page):
            body = page.text if not page.is_empty else "[EMPTY PAGE]"
            blocks.append(f"[Page {page.page_number}]\n{body}")
        return "\n\n".join(blocks)


def preserve_paragraphs(raw_text: str) -> str:
    """Normalize line breaks while preserving paragraph boundaries and de-hyphenating wraps."""
    if not raw_text:
        return ""

    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    # Split on blank lines (two or more newlines with optional whitespace).
    raw_paragraphs = re.split(r"\n[ \t]*\n+", normalized)
    cleaned_paragraphs: list[str] = []

    for block in raw_paragraphs:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue

        merged_lines: list[str] = []
        idx = 0
        while idx < len(lines):
            current = lines[idx]
            # Merge soft-wrapped hyphenation when next line starts with a lowercase word.
            while (
                current.endswith("-")
                and len(current) >= 2
                and current[-2].isalpha()
                and idx + 1 < len(lines)
                and lines[idx + 1]
                and lines[idx + 1][0].islower()
            ):
                current = current[:-1] + lines[idx + 1]
                idx += 1
            merged_lines.append(current)
            idx += 1

        # If a block contains short standalone heading-like first line followed by prose,
        # keep it separated so chapter detection and readability benefit.
        if len(merged_lines) >= 2 and _looks_like_heading_line(merged_lines[0]):
            cleaned_paragraphs.append(merged_lines[0])
            cleaned_paragraphs.append(" ".join(merged_lines[1:]))
        else:
            cleaned_paragraphs.append(" ".join(merged_lines))

    return "\n\n".join(cleaned_paragraphs).strip()


def _looks_like_heading_line(line: str) -> bool:
    if len(line) > 80:
        return False
    if line.endswith((".", "!", "?", ",", ";")):
        return False
    return bool(
        re.match(
            r"^(?:chapter|part|lesson|habit|principle|rule|section)\b",
            line,
            re.IGNORECASE,
        )
        or line.isupper()
    )


def extract_pdf(pdf_path: str | Path) -> ExtractedBook:
    """Extract text page by page from a digital PDF using pdfplumber and pypdf."""
    path = Path(pdf_path)
    if not path.exists() or not path.is_file():
        raise PDFExtractionError(f"PDF file not found: {path}")

    try:
        pypdf_reader = PdfReader(str(path), strict=False)
        if pypdf_reader.is_encrypted:
            decrypt_result = pypdf_reader.decrypt("")
            if decrypt_result == 0:
                raise PDFExtractionError(
                    f"PDF file is password-encrypted and cannot be extracted: {path}"
                )
        total_pages = len(pypdf_reader.pages)
    except PDFExtractionError:
        raise
    except (PdfReadError, OSError, ValueError, Exception) as exc:
        raise PDFExtractionError(f"Failed to read malformed PDF {path}: {exc}") from exc

    if total_pages == 0:
        raise PDFExtractionError(f"PDF contains zero pages: {path}")

    metadata = pypdf_reader.metadata or {}
    title = str(metadata.get("/Title") or path.stem).strip() or path.stem
    author = str(metadata.get("/Author") or "Unknown").strip() or "Unknown"

    extracted_pages: list[ExtractedPage] = []
    empty_pages: list[int] = []

    try:
        with pdfplumber.open(str(path)) as plumber_pdf:
            if len(plumber_pdf.pages) != total_pages:
                _LOGGER.warning(
                    "Page count mismatch between pypdf (%d) and pdfplumber (%d); using min count.",
                    total_pages,
                    len(plumber_pdf.pages),
                )
                total_pages = min(total_pages, len(plumber_pdf.pages))

            for index in range(total_pages):
                page_number = index + 1
                raw_text = ""
                extractor_used: Literal["pdfplumber", "pypdf", "none"] = "none"

                try:
                    plumber_text = plumber_pdf.pages[index].extract_text(
                        x_tolerance=2, y_tolerance=3
                    )
                    if plumber_text and plumber_text.strip():
                        raw_text = plumber_text
                        extractor_used = "pdfplumber"
                except Exception as exc:
                    _LOGGER.warning(
                        "pdfplumber failed on page %d; falling back to pypdf: %s",
                        page_number,
                        exc,
                    )

                if not raw_text.strip():
                    try:
                        pypdf_text = pypdf_reader.pages[index].extract_text() or ""
                        if pypdf_text.strip():
                            raw_text = pypdf_text
                            extractor_used = "pypdf"
                    except Exception as exc:
                        _LOGGER.warning(
                            "pypdf failed on page %d: %s", page_number, exc
                        )

                cleaned = preserve_paragraphs(raw_text)
                is_empty = len(cleaned) == 0
                if is_empty:
                    empty_pages.append(page_number)
                    extractor_used = "none"

                extracted_pages.append(
                    ExtractedPage(
                        page_number=page_number,
                        text=cleaned,
                        raw_text=raw_text,
                        is_empty=is_empty,
                        char_count=len(cleaned),
                        extractor_used=extractor_used,
                    )
                )
    except PDFExtractionError:
        raise
    except Exception as exc:
        raise PDFExtractionError(f"Failed while extracting pages from {path}: {exc}") from exc

    if len(empty_pages) == total_pages:
        raise PDFExtractionError(
            f"All {total_pages} pages in {path} are empty (possibly a scanned image-only PDF)."
        )

    _LOGGER.info(
        "Extracted PDF %s: %d pages (%d empty).",
        path.name,
        total_pages,
        len(empty_pages),
    )

    return ExtractedBook(
        source_path=str(path),
        title=title,
        author=author,
        total_pages=total_pages,
        empty_pages=empty_pages,
        pages=extracted_pages,
    )
