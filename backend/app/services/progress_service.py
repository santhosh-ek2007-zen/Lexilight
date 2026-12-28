"""Reading progress and demonstrated-understanding progress persistence service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.book import Book, Chapter, Lesson
from app.models.learning import (
    CaseResponse,
    CaseStudy,
    RecallAttempt,
    RecallQuestion,
    ReviewHistory,
    ReviewSchedule,
)
from app.models.progress import ReadingProgress
from app.schemas.progress import (
    ChapterProgressBreakdown,
    DemonstratedUnderstandingMetrics,
    LearningProgressResponse,
    ReadingCompletionMetrics,
    ReadingProgressRequest,
    ReadingProgressResponse,
)
from app.services.book_service import get_owned_book
from app.services.chapter_service import get_owned_chapter
from app.services.learning_engine_service import ensure_review_schedule


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def upsert_reading_progress(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: ReadingProgressRequest,
) -> ReadingProgressResponse:
    """Create or update reading progress for a user's chapter."""
    book, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    now = datetime.now(timezone.utc)

    record = db.scalar(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user_id,
            ReadingProgress.chapter_id == chapter.id,
        )
    )
    if record is None:
        record = ReadingProgress(
            user_id=user_id,
            book_id=book.id,
            chapter_id=chapter.id,
            mode=payload.mode,
            scroll_position=payload.scroll_position,
            completed=payload.completed,
            last_read_at=now,
        )
        db.add(record)
    else:
        record.mode = payload.mode
        record.scroll_position = payload.scroll_position
        record.completed = payload.completed
        record.last_read_at = now

    if payload.completed:
        ensure_review_schedule(
            db,
            user_id=user_id,
            book_id=book.id,
            chapter_id=chapter.id,
            now=now,
            commit=False,
        )

    db.commit()
    db.refresh(record)
    return ReadingProgressResponse(
        id=record.id,
        book_id=record.book_id,
        chapter_id=record.chapter_id,
        mode=record.mode,
        scroll_position=record.scroll_position,
        completed=record.completed,
        last_read_at=record.last_read_at,
    )


def get_book_reading_progress(
    db: Session, *, book_id: uuid.UUID, user_id: uuid.UUID
) -> list[ReadingProgressResponse]:
    """List all chapter reading progress records for a user's book."""
    book = get_owned_book(db, book_id=book_id, user_id=user_id)
    rows = db.scalars(
        select(ReadingProgress)
        .where(
            ReadingProgress.user_id == user_id,
            ReadingProgress.book_id == book.id,
        )
        .order_by(ReadingProgress.last_read_at.desc())
    ).all()
    return [
        ReadingProgressResponse(
            id=r.id,
            book_id=r.book_id,
            chapter_id=r.chapter_id,
            mode=r.mode,
            scroll_position=r.scroll_position,
            completed=r.completed,
            last_read_at=r.last_read_at,
        )
        for r in rows
    ]


def get_learning_progress(
    db: Session,
    *,
    user_id: uuid.UUID,
    book_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> LearningProgressResponse:
    """Compute progress separating reading completion from demonstrated understanding."""
    ref_now = now or datetime.now(timezone.utc)

    if book_id is not None:
        book = get_owned_book(db, book_id=book_id, user_id=user_id)
        book_ids = [book.id]
    else:
        book_ids = list(
            db.scalars(select(Book.id).where(Book.user_id == user_id)).all()
        )

    if not book_ids:
        return LearningProgressResponse(
            book_id=book_id,
            chapters_read=0,
            lessons_studied=0,
            questions_answered=0,
            case_studies_completed=0,
            reviews_due=0,
            reviews_completed=0,
            reading_completion=ReadingCompletionMetrics(
                chapters_read=0, total_chapters=0, completion_rate=0.0
            ),
            demonstrated_understanding=DemonstratedUnderstandingMetrics(
                lessons_studied=0,
                total_verified_lessons=0,
                questions_answered=0,
                total_questions=0,
                questions_correct=0,
                average_recall_score=None,
                case_studies_completed=0,
                total_case_studies=0,
                average_case_score=None,
                reviews_due=0,
                reviews_completed=0,
                understanding_rate=0.0,
            ),
            chapters=[],
        )

    chapters = list(
        db.scalars(
            select(Chapter)
            .where(Chapter.book_id.in_(book_ids))
            .order_by(Chapter.book_id, Chapter.chapter_index)
        ).all()
    )
    chapter_ids = [c.id for c in chapters]

    reading_rows = db.scalars(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user_id,
            ReadingProgress.chapter_id.in_(chapter_ids),
        )
    ).all() if chapter_ids else []
    read_chapter_ids = {r.chapter_id for r in reading_rows if r.completed}

    lessons = db.scalars(
        select(Lesson).where(
            Lesson.chapter_id.in_(chapter_ids),
            Lesson.verification_status == "verified",
        )
    ).all() if chapter_ids else []

    questions = db.scalars(
        select(RecallQuestion).where(RecallQuestion.chapter_id.in_(chapter_ids))
    ).all() if chapter_ids else []
    question_ids = [q.id for q in questions]

    attempts = db.scalars(
        select(RecallAttempt).where(
            RecallAttempt.user_id == user_id,
            RecallAttempt.recall_question_id.in_(question_ids),
        )
    ).all() if question_ids else []

    case_studies = db.scalars(
        select(CaseStudy).where(CaseStudy.chapter_id.in_(chapter_ids))
    ).all() if chapter_ids else []
    case_study_ids = [cs.id for cs in case_studies]

    case_responses = db.scalars(
        select(CaseResponse).where(
            CaseResponse.user_id == user_id,
            CaseResponse.case_study_id.in_(case_study_ids),
        )
    ).all() if case_study_ids else []

    schedules = db.scalars(
        select(ReviewSchedule).where(
            ReviewSchedule.user_id == user_id,
            ReviewSchedule.chapter_id.in_(chapter_ids),
        )
    ).all() if chapter_ids else []
    schedule_ids = [s.id for s in schedules]

    review_histories = db.scalars(
        select(ReviewHistory).where(
            ReviewHistory.user_id == user_id,
            ReviewHistory.review_schedule_id.in_(schedule_ids),
        )
    ).all() if schedule_ids else []

    # Index attempts and responses
    attempts_by_q: dict[uuid.UUID, list[RecallAttempt]] = {}
    for a in attempts:
        attempts_by_q.setdefault(a.recall_question_id, []).append(a)

    responses_by_cs: dict[uuid.UUID, list[CaseResponse]] = {}
    for cr in case_responses:
        responses_by_cs.setdefault(cr.case_study_id, []).append(cr)

    history_by_schedule: dict[uuid.UUID, list[ReviewHistory]] = {}
    for h in review_histories:
        history_by_schedule.setdefault(h.review_schedule_id, []).append(h)

    # Track lessons studied via active engagement (recall attempts, case responses, or completed reading)
    lessons_by_chapter: dict[uuid.UUID, list[Lesson]] = {}
    lesson_code_to_id_by_chapter: dict[uuid.UUID, dict[str, uuid.UUID]] = {}
    for l in lessons:
        lessons_by_chapter.setdefault(l.chapter_id, []).append(l)
        lesson_code_to_id_by_chapter.setdefault(l.chapter_id, {})[l.lesson_code] = l.id

    questions_by_chapter: dict[uuid.UUID, list[RecallQuestion]] = {}
    for q in questions:
        questions_by_chapter.setdefault(q.chapter_id, []).append(q)

    case_by_chapter: dict[uuid.UUID, CaseStudy] = {cs.chapter_id: cs for cs in case_studies}
    schedules_by_chapter: dict[uuid.UUID, list[ReviewSchedule]] = {}
    for s in schedules:
        schedules_by_chapter.setdefault(s.chapter_id, []).append(s)

    studied_lesson_ids: set[uuid.UUID] = set()
    for ch in chapters:
        ch_lessons = lessons_by_chapter.get(ch.id, [])
        if ch.id in read_chapter_ids:
            for l in ch_lessons:
                studied_lesson_ids.add(l.id)
        for q in questions_by_chapter.get(ch.id, []):
            if q.id in attempts_by_q and q.lesson_id is not None:
                studied_lesson_ids.add(q.lesson_id)
        cs = case_by_chapter.get(ch.id)
        if cs is not None and cs.id in responses_by_cs:
            code_map = lesson_code_to_id_by_chapter.get(ch.id, {})
            for code in cs.linked_lesson_codes or []:
                if code in code_map:
                    studied_lesson_ids.add(code_map[code])

    breakdowns: list[ChapterProgressBreakdown] = []
    total_questions_answered = 0
    total_questions_correct = 0
    total_cases_completed = 0
    total_reviews_due = 0
    total_reviews_completed = 0

    recall_scores: list[float] = []
    case_scores: list[float] = []

    for ch in chapters:
        ch_lessons = lessons_by_chapter.get(ch.id, [])
        ch_questions = questions_by_chapter.get(ch.id, [])
        ch_answered = sum(1 for q in ch_questions if q.id in attempts_by_q)
        ch_correct = 0
        for q in ch_questions:
            q_attempts = attempts_by_q.get(q.id, [])
            if any(a.is_correct for a in q_attempts):
                ch_correct += 1
            best_score = max((a.score for a in q_attempts if a.score is not None), default=None)
            if best_score is not None:
                recall_scores.append(best_score)

        cs = case_by_chapter.get(ch.id)
        ch_case_done = cs is not None and cs.id in responses_by_cs
        if cs is not None and ch_case_done:
            best_cs_score = max(
                (r.score for r in responses_by_cs[cs.id] if r.score is not None),
                default=None,
            )
            if best_cs_score is not None:
                case_scores.append(best_cs_score)

        ch_schedules = schedules_by_chapter.get(ch.id, [])
        ch_reviews_due = sum(
            1
            for s in ch_schedules
            if s.status == "scheduled" and _as_utc(s.next_review_at) <= ref_now
        )
        ch_reviews_completed = sum(
            len(history_by_schedule.get(s.id, [])) for s in ch_schedules
        )

        total_questions_answered += ch_answered
        total_questions_correct += ch_correct
        if ch_case_done:
            total_cases_completed += 1
        total_reviews_due += ch_reviews_due
        total_reviews_completed += ch_reviews_completed

        ch_lessons_studied = sum(1 for l in ch_lessons if l.id in studied_lesson_ids)
        understanding_demonstrated = (ch_correct > 0) or ch_case_done or (ch_reviews_completed > 0)

        breakdowns.append(
            ChapterProgressBreakdown(
                book_id=ch.book_id,
                chapter_id=ch.id,
                chapter_index=ch.chapter_index,
                chapter_title=ch.title,
                reading_completed=ch.id in read_chapter_ids,
                lessons_studied=ch_lessons_studied,
                total_verified_lessons=len(ch_lessons),
                questions_answered=ch_answered,
                total_questions=len(ch_questions),
                questions_correct=ch_correct,
                case_study_completed=ch_case_done,
                reviews_due=ch_reviews_due,
                reviews_completed=ch_reviews_completed,
                understanding_demonstrated=understanding_demonstrated,
            )
        )

    total_chapters = len(chapters)
    chapters_read = len(read_chapter_ids)
    reading_rate = round(chapters_read / total_chapters, 4) if total_chapters else 0.0

    total_questions = len(questions)
    total_case_studies = len(case_studies)
    total_verified_lessons = len(lessons)

    # Understanding rate combines recall accuracy/completion + case study completion
    understanding_components: list[float] = []
    if total_questions > 0:
        understanding_components.append(total_questions_correct / total_questions)
    if total_case_studies > 0:
        understanding_components.append(total_cases_completed / total_case_studies)
    understanding_rate = (
        round(sum(understanding_components) / len(understanding_components), 4)
        if understanding_components
        else 0.0
    )

    avg_recall = round(sum(recall_scores) / len(recall_scores), 4) if recall_scores else None
    avg_case = round(sum(case_scores) / len(case_scores), 4) if case_scores else None

    return LearningProgressResponse(
        book_id=book_id,
        chapters_read=chapters_read,
        lessons_studied=len(studied_lesson_ids),
        questions_answered=total_questions_answered,
        case_studies_completed=total_cases_completed,
        reviews_due=total_reviews_due,
        reviews_completed=total_reviews_completed,
        reading_completion=ReadingCompletionMetrics(
            chapters_read=chapters_read,
            total_chapters=total_chapters,
            completion_rate=reading_rate,
        ),
        demonstrated_understanding=DemonstratedUnderstandingMetrics(
            lessons_studied=len(studied_lesson_ids),
            total_verified_lessons=total_verified_lessons,
            questions_answered=total_questions_answered,
            total_questions=total_questions,
            questions_correct=total_questions_correct,
            average_recall_score=avg_recall,
            case_studies_completed=total_cases_completed,
            total_case_studies=total_case_studies,
            average_case_score=avg_case,
            reviews_due=total_reviews_due,
            reviews_completed=total_reviews_completed,
            understanding_rate=understanding_rate,
        ),
        chapters=breakdowns,
    )
