"""Tests for lesson extraction, programmatic quote matching, and semantic verification."""

from __future__ import annotations

from pathlib import Path

from app.ai.schemas.lessons import ExtractedLesson, LessonExtractionOutput
from app.pipelines.chapter_detection import detect_chapters, extract_chapter_content
from app.pipelines.lesson_extraction import extract_lessons
from app.pipelines.lesson_verification import (
    normalize_for_quote_match,
    verify_lesson_programmatically,
    verify_lessons,
)
from app.pipelines.pdf_extraction import extract_pdf
from tests.conftest import ScriptedMockProvider, make_gateway, make_json_response


def test_programmatic_quote_matching_normalizes_whitespace_and_preserves_quote(
    sample_book_pdf: Path,
) -> None:
    book = extract_pdf(sample_book_pdf)
    chapters = detect_chapters(book)
    ch1 = extract_chapter_content(book, chapters[0])

    # Multi-line whitespace + smart quotes should still match while preserving original source_quote
    original_quote = "“Tiny daily improvements”   appear invisible on any single Tuesday"
    # Wait: book text has no quotation marks around Tiny daily improvements, so test whitespace/case normalization:
    ws_quote = "Tiny daily   improvements appear invisible\n  on any single Tuesday,"
    lesson = ExtractedLesson(
        lesson_id="ch01_l01",
        concept="Compounding",
        explanation="Small improvements compound over time.",
        source_quote=ws_quote,
        source_pages=[2],
        importance="core",
    )
    detail = verify_lesson_programmatically(lesson, ch1)
    assert detail.quote_found is True
    assert detail.pages_valid is True
    assert detail.matched_pages == [2]
    assert lesson.source_quote == ws_quote
    assert normalize_for_quote_match("“Hello”—world") == '"hello"-world'


def test_programmatic_verification_rejects_wrong_page_and_hallucinated_quote(
    sample_book_pdf: Path,
) -> None:
    book = extract_pdf(sample_book_pdf)
    chapters = detect_chapters(book)
    ch1 = extract_chapter_content(book, chapters[0])

    wrong_page_lesson = ExtractedLesson(
        lesson_id="ch01_l01",
        concept="First two minutes",
        explanation="Keep starting effortless.",
        source_quote="Make the first two minutes of any habit effortless",
        source_pages=[2],  # Actually on page 4!
        importance="core",
    )
    detail_wrong_page = verify_lesson_programmatically(wrong_page_lesson, ch1)
    assert detail_wrong_page.pages_valid is False
    assert "found on chapter page(s) [4]" in (detail_wrong_page.failure_reason or "")

    out_of_chapter_lesson = ExtractedLesson(
        lesson_id="ch01_l02",
        concept="Out of range",
        explanation="Cites page 99.",
        source_quote="Tiny daily improvements appear invisible",
        source_pages=[99],
        importance="supporting",
    )
    detail_ooc = verify_lesson_programmatically(out_of_chapter_lesson, ch1)
    assert detail_ooc.pages_valid is False
    assert detail_ooc.invalid_pages == [99]

    hallucinated_lesson = ExtractedLesson(
        lesson_id="ch01_l03",
        concept="Fake claim",
        explanation="Completely invented sentence.",
        source_quote="Sleep 14 hours a day to triple productivity.",
        source_pages=[2],
        importance="core",
    )
    detail_fake = verify_lesson_programmatically(hallucinated_lesson, ch1)
    assert detail_fake.quote_found is False


def test_two_level_lesson_verification_filters_distorted_and_ungrounded_lessons(
    sample_book_pdf: Path, test_settings
) -> None:
    book = extract_pdf(sample_book_pdf)
    chapters = detect_chapters(book)
    ch1 = extract_chapter_content(book, chapters[0])

    extraction_payload = {
        "chapter_title": ch1.title,
        "lessons": [
            {
                "lesson_id": "ch01_l01",
                "concept": "Compounding Systems",
                "explanation": "Daily small improvements compound over a year into meaningful change.",
                "source_quote": "Tiny daily improvements appear invisible on any single Tuesday, yet over a year they compound into transformative results that reshape your trajectory.",
                "source_pages": [2],
                "importance": "core",
            },
            {
                "lesson_id": "ch01_l02",
                "concept": "Never Set Goals",
                "explanation": "Goals are harmful and you should never plan anything in life.",
                "source_quote": "Focus on the daily system you repeat rather than obsessing over a distant goal.",
                "source_pages": [2],
                "importance": "supporting",
            },
            {
                "lesson_id": "ch01_l03",
                "concept": "Hallucinated Quote",
                "explanation": "Invented claim not in book.",
                "source_quote": "This sentence does not exist anywhere in the book.",
                "source_pages": [4],
                "importance": "illustrative",
            },
        ],
    }
    semantic_payload = {
        "verifications": [
            {
                "lesson_id": "ch01_l01",
                "supported": True,
                "meaning_preserved": True,
                "approved": True,
                "distortion_notes": "",
                "rationale": "Directly supported by page 2 quote.",
                "evidence_excerpt": "they compound into transformative results",
            },
            {
                "lesson_id": "ch01_l02",
                "supported": False,
                "meaning_preserved": False,
                "approved": False,
                "distortion_notes": "Author advises not obsessing over distant goals, not banning all planning.",
                "rationale": "Overstates and distorts the author's meaning.",
                "evidence_excerpt": "rather than obsessing over a distant goal",
            },
        ]
    }

    provider = ScriptedMockProvider(
        [make_json_response(extraction_payload), make_json_response(semantic_payload)]
    )
    gateway = make_gateway(test_settings, provider)

    extracted: LessonExtractionOutput = extract_lessons(ch1, gateway, book_id="b1", user_id="u1")
    result = verify_lessons(extracted, ch1, gateway, book_id="b1", user_id="u1")

    assert len(result.verified_lessons) == 1
    assert result.verified_lessons[0].lesson_id == "ch01_l01"
    assert result.verified_lessons[0].programmatic_evidence.matched_pages == [2]
    assert result.verified_lessons[0].semantic_evidence.approved is True

    assert len(result.rejected_lessons) == 2
    rejected_by_id = {r.lesson.lesson_id: r for r in result.rejected_lessons}
    assert rejected_by_id["ch01_l02"].stage == "semantic"
    assert rejected_by_id["ch01_l03"].stage == "programmatic"
