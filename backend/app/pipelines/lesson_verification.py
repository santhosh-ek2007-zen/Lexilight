"""Two-level lesson verification: programmatic quote/page grounding + AI semantic audit."""

from __future__ import annotations

import re

from app.ai.gateway import AIGateway
from app.ai.prompts.templates import build_lesson_semantic_verification_prompt
from app.ai.schemas.lessons import (
    ExtractedLesson,
    LessonExtractionOutput,
    LessonVerificationResult,
    ProgrammaticVerificationDetail,
    RejectedLesson,
    SemanticVerificationOutput,
    VerifiedLesson,
)
from app.core.logging import get_logger
from app.pipelines.chapter_detection import ChapterContent

_LOGGER = get_logger("pipelines.lesson_verification")


def normalize_for_quote_match(text: str) -> str:
    """Normalize whitespace, soft hyphens, quotes, and dashes for robust quote matching."""
    if not text:
        return ""
    replacements = {
        "\u00ad": "",  # soft hyphen
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
    }
    normalized = text
    for src, dst in replacements.items():
        normalized = normalized.replace(src, dst)
    # Remove soft line-break hyphenation if present in quotes
    normalized = re.sub(r"([A-Za-z])-\s+([a-z])", r"\1\2", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip().lower()
    return normalized


def verify_lesson_programmatically(
    lesson: ExtractedLesson,
    chapter: ChapterContent,
) -> ProgrammaticVerificationDetail:
    """Check that cited source_pages are valid and source_quote appears in those pages."""
    page_map = {p.page_number: p for p in chapter.pages}
    valid_page_nums = set(page_map.keys())
    invalid_pages = [p for p in lesson.source_pages if p not in valid_page_nums]
    pages_valid = len(invalid_pages) == 0 and len(lesson.source_pages) > 0

    normalized_quote = normalize_for_quote_match(lesson.source_quote)
    if not normalized_quote:
        return ProgrammaticVerificationDetail(
            lesson_id=lesson.lesson_id,
            quote_found=False,
            pages_valid=pages_valid,
            matched_pages=[],
            invalid_pages=invalid_pages,
            failure_reason="Source quote is empty after normalization.",
        )

    matched_cited_pages: list[int] = []
    for page_num in lesson.source_pages:
        page = page_map.get(page_num)
        if page is None or page.is_empty:
            continue
        if normalized_quote in normalize_for_quote_match(page.text) or (
            normalized_quote in normalize_for_quote_match(page.raw_text)
        ):
            matched_cited_pages.append(page_num)

    # Support quotes spanning consecutive cited pages (e.g. [12, 13]).
    spanning_match = False
    if not matched_cited_pages and pages_valid and len(lesson.source_pages) > 1:
        combined_cited = " ".join(
            page_map[p].text for p in sorted(lesson.source_pages) if p in page_map and not page_map[p].is_empty
        )
        if normalized_quote in normalize_for_quote_match(combined_cited):
            spanning_match = True
            matched_cited_pages = sorted(lesson.source_pages)

    if pages_valid and (matched_cited_pages or spanning_match):
        return ProgrammaticVerificationDetail(
            lesson_id=lesson.lesson_id,
            quote_found=True,
            pages_valid=True,
            matched_pages=matched_cited_pages,
            invalid_pages=[],
            failure_reason=None,
        )

    # Diagnostic check: see if quote exists on other pages inside the chapter.
    chapter_matches: list[int] = []
    for page in chapter.pages:
        if page.is_empty:
            continue
        if normalized_quote in normalize_for_quote_match(page.text) or (
            normalized_quote in normalize_for_quote_match(page.raw_text)
        ):
            chapter_matches.append(page.page_number)

    if not chapter_matches:
        combined_chapter = " ".join(p.text for p in chapter.pages if not p.is_empty)
        if normalized_quote in normalize_for_quote_match(combined_chapter):
            chapter_matches = [p.page_number for p in chapter.pages if not p.is_empty]

    reasons: list[str] = []
    if not pages_valid:
        reasons.append(
            f"Invalid page reference(s) {invalid_pages} outside chapter pages {chapter.start_page}..{chapter.end_page}."
        )
    if chapter_matches:
        reasons.append(
            f"Quote was not found on cited page(s) {lesson.source_pages}; found on chapter page(s) {chapter_matches}."
        )
    else:
        reasons.append("Source quote does not appear in extracted chapter text.")

    return ProgrammaticVerificationDetail(
        lesson_id=lesson.lesson_id,
        quote_found=bool(chapter_matches),
        pages_valid=False if not pages_valid or not matched_cited_pages else True,
        matched_pages=chapter_matches,
        invalid_pages=invalid_pages,
        failure_reason=" ".join(reasons),
    )


def verify_lessons(
    extraction: LessonExtractionOutput,
    chapter: ChapterContent,
    gateway: AIGateway,
    *,
    book_id: str,
    user_id: str,
) -> LessonVerificationResult:
    """Run programmatic quote/page verification followed by AI semantic verification."""
    page_map = {p.page_number: p for p in chapter.pages}
    prog_passed: list[tuple[ExtractedLesson, ProgrammaticVerificationDetail]] = []
    rejected: list[RejectedLesson] = []

    for lesson in extraction.lessons:
        detail = verify_lesson_programmatically(lesson, chapter)
        if detail.quote_found and detail.pages_valid:
            prog_passed.append((lesson, detail))
        else:
            rejected.append(
                RejectedLesson(
                    lesson=lesson,
                    stage="programmatic",
                    reasons=[detail.failure_reason or "Programmatic verification failed."],
                    programmatic_detail=detail,
                    semantic_detail=None,
                )
            )

    verified: list[VerifiedLesson] = []
    if prog_passed:
        lessons_with_context = []
        for lesson, _ in prog_passed:
            cited_context = "\n\n".join(
                f"[Page {p}]\n{page_map[p].text}"
                for p in lesson.source_pages
                if p in page_map and not page_map[p].is_empty
            )
            lessons_with_context.append(
                {
                    "lesson_id": lesson.lesson_id,
                    "concept": lesson.concept,
                    "explanation": lesson.explanation,
                    "source_quote": lesson.source_quote,
                    "source_pages": lesson.source_pages,
                    "cited_chapter_context": cited_context,
                }
            )

        prompt = build_lesson_semantic_verification_prompt(lessons_with_context)
        semantic_result = gateway.generate_structured(
            prompt,
            SemanticVerificationOutput,
            book_id=book_id,
            user_id=user_id,
            temperature=0.0,
        )
        verdict_by_id = {v.lesson_id: v for v in semantic_result.data.verifications}

        for lesson, prog_detail in prog_passed:
            verdict = verdict_by_id.get(lesson.lesson_id)
            if verdict is None:
                rejected.append(
                    RejectedLesson(
                        lesson=lesson,
                        stage="semantic",
                        reasons=["AI semantic verifier omitted this lesson from audit output."],
                        programmatic_detail=prog_detail,
                        semantic_detail=None,
                    )
                )
                continue

            if verdict.approved and verdict.supported and verdict.meaning_preserved:
                verified.append(
                    VerifiedLesson(
                        lesson_id=lesson.lesson_id,
                        concept=lesson.concept,
                        explanation=lesson.explanation,
                        source_quote=lesson.source_quote,
                        source_pages=lesson.source_pages,
                        importance=lesson.importance,
                        programmatic_evidence=prog_detail,
                        semantic_evidence=verdict,
                    )
                )
            else:
                fail_reasons = []
                if not verdict.supported:
                    fail_reasons.append("Cited source passage does not support the lesson.")
                if not verdict.meaning_preserved:
                    fail_reasons.append("Lesson distorts the author's meaning.")
                if verdict.distortion_notes:
                    fail_reasons.append(verdict.distortion_notes)
                if not fail_reasons:
                    fail_reasons.append(verdict.rationale)
                rejected.append(
                    RejectedLesson(
                        lesson=lesson,
                        stage="semantic",
                        reasons=fail_reasons,
                        programmatic_detail=prog_detail,
                        semantic_detail=verdict,
                    )
                )

    _LOGGER.info(
        "Lesson verification for Chapter %d: %d verified, %d rejected.",
        chapter.chapter_index,
        len(verified),
        len(rejected),
    )

    return LessonVerificationResult(
        chapter_index=chapter.chapter_index,
        chapter_title=chapter.title,
        verified_lessons=verified,
        rejected_lessons=rejected,
        all_passed=len(rejected) == 0 and len(verified) > 0,
    )
