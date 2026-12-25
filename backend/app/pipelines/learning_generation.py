"""Active recall question and practical case study generation from verified lessons."""

from __future__ import annotations

from app.ai.gateway import AIGateway
from app.ai.prompts.templates import build_learning_generation_prompt
from app.ai.schemas.learning import LearningPack
from app.ai.schemas.lessons import VerifiedLesson
from app.ai.schemas.story import StoryEpisode
from app.core.exceptions import PipelineError
from app.core.logging import get_logger

_LOGGER = get_logger("pipelines.learning_generation")


def generate_learning_pack(
    *,
    chapter_index: int,
    chapter_title: str,
    verified_lessons: list[VerifiedLesson],
    gateway: AIGateway,
    book_id: str,
    user_id: str,
    episode: StoryEpisode | None = None,
) -> LearningPack:
    """Generate 3 active recall questions, 1 case study, outcomes, and feedback guidance."""
    if not verified_lessons:
        raise PipelineError(
            "Cannot generate learning pack without at least one verified lesson."
        )

    prompt = build_learning_generation_prompt(
        chapter_index=chapter_index,
        chapter_title=chapter_title,
        verified_lessons=verified_lessons,
        episode=episode,
    )
    result = gateway.generate_structured(
        prompt,
        LearningPack,
        book_id=book_id,
        user_id=user_id,
        temperature=0.3,
        max_tokens=3072,
    )

    pack = result.data
    valid_ids = {lesson.lesson_id for lesson in verified_lessons}
    fallback_id = verified_lessons[0].lesson_id

    normalized_questions = []
    for idx, q in enumerate(pack.recall_questions, start=1):
        lid = q.lesson_id if q.lesson_id in valid_ids else fallback_id
        qid = q.question_id.strip() or f"ch{chapter_index:02d}_q{idx}"
        normalized_questions.append(
            q.model_copy(update={"question_id": qid, "lesson_id": lid})
        )

    linked_ids = [lid for lid in pack.case_study.linked_lesson_ids if lid in valid_ids]
    if not linked_ids:
        linked_ids = [fallback_id]
    normalized_case = pack.case_study.model_copy(update={"linked_lesson_ids": linked_ids})

    final_pack = pack.model_copy(
        update={
            "chapter_index": chapter_index,
            "recall_questions": normalized_questions,
            "case_study": normalized_case,
        }
    )
    _LOGGER.info(
        "Generated LearningPack for Chapter %d (%d recall questions, 1 case study).",
        chapter_index,
        len(final_pack.recall_questions),
    )
    return final_pack
