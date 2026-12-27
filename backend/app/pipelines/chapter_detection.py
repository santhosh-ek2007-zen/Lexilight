"""Chapter boundary detection and manual boundary confirmation/editing."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.core.exceptions import ChapterDetectionError
from app.core.logging import get_logger
from app.pipelines.pdf_extraction import ExtractedBook, ExtractedPage

_LOGGER = get_logger("pipelines.chapter_detection")

_NUMBER_WORDS = (
    "one|two|three|four|five|six|seven|eight|nine|ten|"
    "eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty"
)

_HIGH_CONFIDENCE_RE = re.compile(
    rf"^(?:chapter|lesson|habit|principle|rule)\s+(?:\d+|[IVXLCDM]+|{_NUMBER_WORDS})\b(?:\s*[:.\-—–]\s*(.+))?$",
    re.IGNORECASE,
)
_MEDIUM_CONFIDENCE_RE = re.compile(
    r"^(?:(\d{1,2})\s*[.:|—–-]\s+([A-Z][A-Za-z0-9 ,'\-]{3,70})|PART\s+(?:\d+|[IVXLCDM]+)(?:\s*[:.\-—–]\s*(.+))?)$"
)
_TOC_LINE_RE = re.compile(r".+\s+\.{2,}\s*\d+$|^(?:chapter|part|lesson)\s+.+\s+\d+$", re.IGNORECASE)


class ChapterBoundary(BaseModel):
    """Detected or manually edited chapter page span."""

    chapter_index: int = Field(..., ge=1)
    title: str = Field(..., min_length=1)
    start_page: int = Field(..., ge=1)
    end_page: int = Field(..., ge=1)
    confidence: Literal["high", "medium", "low"] = "high"
    detection_source: Literal["heading_pattern", "fallback_full_book", "manual"] = "heading_pattern"
    confirmed: bool = False


class ChapterContent(BaseModel):
    """Resolved chapter text with explicit page anchors."""

    chapter_index: int
    title: str
    start_page: int
    end_page: int
    pages: list[ExtractedPage]
    page_tagged_text: str
    full_text: str


def _is_toc_page(page: ExtractedPage) -> bool:
    """Detect Table of Contents pages so listed chapters do not trigger false starts."""
    lines = [line.strip() for line in page.raw_text.splitlines() if line.strip()]
    if not lines:
        return False
    first_lines = " ".join(lines[:3]).lower()
    if "table of contents" in first_lines or re.match(r"^contents\b", lines[0], re.IGNORECASE):
        return True
    toc_hits = sum(1 for line in lines if _TOC_LINE_RE.match(line))
    return toc_hits >= 4


def _clean_heading_title(raw_line: str, next_line: str | None = None) -> str:
    title = re.sub(r"\s+", " ", raw_line).strip()
    # If the heading line is just "Chapter 1" and the next short line is the subtitle, join them.
    if (
        re.match(rf"^(?:chapter|lesson|habit|principle|rule)\s+(?:\d+|[IVXLCDM]+|{_NUMBER_WORDS})$", title, re.IGNORECASE)
        and next_line
        and 3 <= len(next_line.strip()) <= 80
        and not next_line.strip().endswith((".", "!", "?"))
    ):
        title = f"{title}: {next_line.strip()}"
    return title

def _heading_key(title: str) -> str:
    match = re.match(
        rf"^(chapter|lesson|habit|principle|rule)\s+(\d+|[IVXLCDM]+|{_NUMBER_WORDS})\b",
        title.strip(),
        re.IGNORECASE,
    )
    if match:
        return f"{match.group(1).lower()} {match.group(2).lower()}"
    return re.sub(r"\s+", " ", title).strip().lower()

def detect_chapters(book: ExtractedBook) -> list[ChapterBoundary]:
    """Detect candidate chapter boundaries across an extracted book."""
    candidates: list[tuple[int, str, Literal["high", "medium"]]] = []

    for page in book.pages:
        if page.is_empty or _is_toc_page(page):
            continue

        lines = [line.strip() for line in page.raw_text.splitlines() if line.strip()]
        if not lines:
            lines = [p.strip() for p in page.text.split("\n\n") if p.strip()]

        # Inspect top lines of the page first (most chapters begin near top of a page),
        # and also check paragraph starts for inline multi-chapter PDFs.
        scan_lines = lines[:10]
        matched_on_page = False
        for idx, line in enumerate(scan_lines):
            if len(line) > 100:
                continue
            next_line = scan_lines[idx + 1] if idx + 1 < len(scan_lines) else None

            if _HIGH_CONFIDENCE_RE.match(line):
                candidates.append((page.page_number, _clean_heading_title(line, next_line), "high"))
                matched_on_page = True
                break

            # Require medium patterns to appear near top of page (first 3 non-empty lines)
            if idx < 3 and _MEDIUM_CONFIDENCE_RE.match(line) and not line.endswith("."):
                candidates.append((page.page_number, _clean_heading_title(line, next_line), "medium"))
                matched_on_page = True
                break

        if not matched_on_page and len(lines) > 10:
            # Scan remaining lines only for explicit Chapter/Lesson headings.
            for idx in range(10, len(lines)):
                line = lines[idx]
                if len(line) <= 100 and _HIGH_CONFIDENCE_RE.match(line):
                    next_line = lines[idx + 1] if idx + 1 < len(lines) else None
                    candidates.append(
                        (page.page_number, _clean_heading_title(line, next_line), "high")
                    )
                    break
                
    unique = []
    for cand in candidates:
        if unique and _heading_key(cand[1]) == _heading_key(unique[-1][1]):
            continue
        unique.append(cand)
    candidates = unique

    if not candidates:
        non_empty = [p.page_number for p in book.pages if not p.is_empty]
        start = non_empty[0] if non_empty else 1
        end = non_empty[-1] if non_empty else book.total_pages
        _LOGGER.info("No explicit chapter headings found; falling back to single full-book chapter.")
        return [
            ChapterBoundary(
                chapter_index=1,
                title=book.title,
                start_page=start,
                end_page=end,
                confidence="low",
                detection_source="fallback_full_book",
                confirmed=False,
            )
        ]

    boundaries: list[ChapterBoundary] = []
    for i, (start_page, title, confidence) in enumerate(candidates):
        next_start = candidates[i + 1][0] if i + 1 < len(candidates) else book.total_pages + 1
        end_page = max(start_page, next_start - 1)
        boundaries.append(
            ChapterBoundary(
                chapter_index=i + 1,
                title=title,
                start_page=start_page,
                end_page=end_page,
                confidence=confidence,
                detection_source="heading_pattern",
                confirmed=False,
            )
        )

    _LOGGER.info("Detected %d candidate chapters in %s.", len(boundaries), book.title)
    return boundaries


def validate_boundaries(boundaries: list[ChapterBoundary], total_pages: int) -> list[ChapterBoundary]:
    """Validate chapter boundary ranges, ordering, and non-overlap."""
    if not boundaries:
        raise ChapterDetectionError("At least one chapter boundary is required.")

    sorted_items = sorted(boundaries, key=lambda b: (b.start_page, b.end_page))
    normalized: list[ChapterBoundary] = []
    prev_end = 0

    for idx, item in enumerate(sorted_items, start=1):
        if item.start_page < 1 or item.end_page > total_pages:
            raise ChapterDetectionError(
                f"Chapter {idx} ({item.title!r}) pages {item.start_page}..{item.end_page} "
                f"exceed book range 1..{total_pages}."
            )
        if item.start_page > item.end_page:
            raise ChapterDetectionError(
                f"Chapter {idx} ({item.title!r}) has start_page ({item.start_page}) > end_page ({item.end_page})."
            )
        if item.start_page <= prev_end:
            raise ChapterDetectionError(
                f"Chapter {idx} ({item.title!r}) overlaps previous chapter ending at page {prev_end}."
            )
        prev_end = item.end_page
        normalized.append(item.model_copy(update={"chapter_index": idx}))

    return normalized


def apply_manual_boundary_edits(
    book: ExtractedBook,
    boundaries: list[ChapterBoundary],
    *,
    edits: list[dict] | None = None,
    confirm_all: bool = False,
) -> list[ChapterBoundary]:
    """Apply structured manual edits (update/add/remove) to detected chapter boundaries.

    Each edit dict supports:
      - {"action": "update", "chapter_index": int, "title"?: str, "start_page"?: int, "end_page"?: int}
      - {"action": "add", "title": str, "start_page": int, "end_page": int}
      - {"action": "remove", "chapter_index": int}
    """
    working = {b.chapter_index: b.model_copy() for b in boundaries}

    for edit in edits or []:
        action = edit.get("action")
        if action == "update":
            idx = edit.get("chapter_index")
            if idx not in working:
                raise ChapterDetectionError(f"Cannot update unknown chapter_index {idx}.")
            current = working[idx]
            working[idx] = current.model_copy(
                update={
                    "title": edit.get("title", current.title),
                    "start_page": edit.get("start_page", current.start_page),
                    "end_page": edit.get("end_page", current.end_page),
                    "detection_source": "manual",
                    "confidence": "high",
                    "confirmed": True,
                }
            )
        elif action == "add":
            new_idx = max(working.keys(), default=0) + 1
            working[new_idx] = ChapterBoundary(
                chapter_index=new_idx,
                title=str(edit["title"]),
                start_page=int(edit["start_page"]),
                end_page=int(edit["end_page"]),
                confidence="high",
                detection_source="manual",
                confirmed=True,
            )
        elif action == "remove":
            idx = edit.get("chapter_index")
            if idx not in working:
                raise ChapterDetectionError(f"Cannot remove unknown chapter_index {idx}.")
            del working[idx]
        else:
            raise ChapterDetectionError(f"Unsupported boundary edit action: {action!r}")

    validated = validate_boundaries(list(working.values()), book.total_pages)
    if confirm_all:
        validated = [b.model_copy(update={"confirmed": True}) for b in validated]
    return validated


def extract_chapter_content(book: ExtractedBook, boundary: ChapterBoundary) -> ChapterContent:
    """Slice extracted book pages into a ChapterContent object with preserved page markers."""
    pages = book.get_pages_range(boundary.start_page, boundary.end_page)
    non_empty_pages = [p for p in pages if not p.is_empty]
    if not non_empty_pages:
        raise ChapterDetectionError(
            f"Chapter {boundary.chapter_index} ({boundary.title!r}, pages {boundary.start_page}..{boundary.end_page}) "
            "contains no extractable text."
        )

    page_tagged_text = book.format_pages_for_prompt(boundary.start_page, boundary.end_page)
    full_text = "\n\n".join(p.text for p in non_empty_pages)
    return ChapterContent(
        chapter_index=boundary.chapter_index,
        title=boundary.title,
        start_page=boundary.start_page,
        end_page=boundary.end_page,
        pages=pages,
        page_tagged_text=page_tagged_text,
        full_text=full_text,
    )
