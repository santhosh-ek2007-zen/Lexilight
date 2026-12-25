"""Structured lesson extraction from a single confirmed chapter."""

from __future__ import annotations

from app.ai.gateway import AIGateway
from app.ai.prompts.templates import build_lesson_extraction_prompt
from app.ai.schemas.lessons import ExtractedLesson, LessonExtractionOutput
from app.core.logging import get_logger
from app.pipelines.chapter_detection import ChapterContent

_LOGGER = get_logger("pipelines.lesson_extraction")


def extract_lessons(
    chapter: ChapterContent,
    gateway: AIGateway,
    *,
    book_id: str,
    user_id: str,
) -> LessonExtractionOutput:
    """Extract structured lessons with source quotes and page references from a chapter."""
    prompt = build_lesson_extraction_prompt(
        chapter_index=chapter.chapter_index,
        chapter_title=chapter.title,
        page_tagged_text=chapter.page_tagged_text,
    )
    result = gateway.generate_structured(
        prompt,
        LessonExtractionOutput,
        book_id=book_id,
        user_id=user_id,
        temperature=0.1,
    )

    # Ensure deterministic unique lesson IDs even if model repeats an ID.
    seen_ids: set[str] = set()
    unique_lessons: list[ExtractedLesson] = []
    for idx, lesson in enumerate(result.data.lessons, start=1):
        candidate_id = lesson.lesson_id.strip()
        if candidate_id in seen_ids or not candidate_id:
            candidate_id = f"ch{chapter.chapter_index:02d}_l{idx:02d}"
        seen_ids.add(candidate_id)
        unique_lessons.append(lesson.model_copy(update={"lesson_id": candidate_id}))

    output = result.data.model_copy(update={"lessons": unique_lessons})
    _LOGGER.info(
        "Extracted %d candidate lessons from Chapter %d (%s).",
        len(output.lessons),
        chapter.chapter_index,
        chapter.title,
    )
    return output
