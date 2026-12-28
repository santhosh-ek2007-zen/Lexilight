"""Learning engine services: active recall evaluation, case study feedback, and spaced repetition."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.prompts.templates import (
    build_case_evaluation_prompt,
    build_recall_evaluation_prompt,
    build_review_evaluation_prompt,
    build_review_situation_prompt,
)
from app.ai.providers.base import AIProvider
from app.ai.schemas.learning import (
    CaseStudyEvaluation,
    RecallEvaluation,
    ReviewEvaluation,
    ReviewSituation,
)
from app.core.config import Settings
from app.core.exceptions import OwnershipError, PipelineError, ResourceNotFoundError
from app.models.book import Book, Chapter, Lesson
from app.models.learning import (
    CaseResponse,
    CaseStudy,
    RecallAttempt,
    RecallQuestion,
    ReviewHistory,
    ReviewSchedule,
)
from app.schemas.learning import (
    CaseResponseItem,
    RecallAttemptResponse,
    ReviewHistoryItem,
    ReviewScheduleResponse,
    ReviewSituationResponse,
    ReviewSubmitResponse,
)
from app.services.chapter_service import get_owned_chapter
from app.services.pipeline_service import PersistentAIGateway

INITIAL_REVIEW_INTERVALS = (1, 3, 7)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _verified_lessons_payload(db: Session, chapter_id: uuid.UUID) -> list[dict]:
    lessons = db.scalars(
        select(Lesson).where(
            Lesson.chapter_id == chapter_id,
            Lesson.verification_status == "verified",
        )
    ).all()
    if not lessons:
        lessons = db.scalars(select(Lesson).where(Lesson.chapter_id == chapter_id)).all()
    return [
        {
            "lesson_id": l.lesson_code,
            "concept": l.concept,
            "explanation": l.explanation,
            "source_quote": l.source_quote,
            "source_pages": list(l.source_pages or []),
        }
        for l in lessons
    ]


def evaluate_and_record_recall_attempt(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    question_id: uuid.UUID,
    user_id: uuid.UUID,
    user_answer: str,
    settings: Settings,
    session_factory: sessionmaker[Session],
    provider: AIProvider | None = None,
) -> RecallAttemptResponse:
    """Evaluate a user's active recall answer against verified lessons and persist the attempt."""
    book, chapter = get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
    )
    question = db.scalar(
        select(RecallQuestion).where(
            RecallQuestion.id == question_id,
            RecallQuestion.chapter_id == chapter.id,
        )
    )
    if question is None:
        raise ResourceNotFoundError("Recall question not found for this chapter.")

    lessons_payload = _verified_lessons_payload(db, chapter.id)
    prompt = build_recall_evaluation_prompt(
        question=question.question,
        expected_answer_points=list(question.expected_answer_points or []),
        user_answer=user_answer.strip(),
        verified_lessons=lessons_payload,
    )
    gateway = PersistentAIGateway(
        settings=settings,
        session_factory=session_factory,
        chapter_id=chapter.id,
        provider=provider,
    )
    result = gateway.generate_structured(
        prompt,
        RecallEvaluation,
        book_id=str(book.id),
        user_id=str(user_id),
        temperature=0.2,
        max_tokens=1024,
    )
    eval_data = result.data

    attempt = RecallAttempt(
        user_id=user_id,
        recall_question_id=question.id,
        user_answer=user_answer.strip(),
        is_correct=eval_data.is_correct,
        score=eval_data.score,
        feedback=eval_data.feedback,
        evaluation_details={
            "strengths": eval_data.strengths,
            "missing_points": eval_data.missing_points,
        },
    )
    db.add(attempt)
    db.flush()

    ensure_review_schedule(
        db,
        user_id=user_id,
        book_id=book.id,
        chapter_id=chapter.id,
        lesson_id=question.lesson_id,
        commit=False,
    )
    db.commit()
    db.refresh(attempt)

    return RecallAttemptResponse(
        id=attempt.id,
        recall_question_id=attempt.recall_question_id,
        user_answer=attempt.user_answer,
        is_correct=attempt.is_correct,
        score=attempt.score,
        feedback=attempt.feedback,
        strengths=eval_data.strengths,
        missing_points=eval_data.missing_points,
        created_at=attempt.created_at,
    )


def evaluate_and_record_case_response(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    case_study_id: uuid.UUID,
    user_id: uuid.UUID,
    user_response: str,
    settings: Settings,
    session_factory: sessionmaker[Session],
    provider: AIProvider | None = None,
) -> CaseResponseItem:
    """Evaluate a user's case study decision against verified lessons with explanatory feedback."""
    book, chapter = get_owned_chapter(
        db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
    )
    case_study = db.scalar(
        select(CaseStudy).where(
            CaseStudy.id == case_study_id,
            CaseStudy.chapter_id == chapter.id,
        )
    )
    if case_study is None:
        raise ResourceNotFoundError("Case study not found for this chapter.")

    lessons_payload = _verified_lessons_payload(db, chapter.id)
    prompt = build_case_evaluation_prompt(
        title=case_study.title,
        scenario=case_study.scenario,
        challenge_question=case_study.challenge_question,
        key_principles=list(case_study.key_principles_to_apply or []),
        sample_guidance=case_study.sample_response_guidance,
        user_response=user_response.strip(),
        verified_lessons=lessons_payload,
    )
    gateway = PersistentAIGateway(
        settings=settings,
        session_factory=session_factory,
        chapter_id=chapter.id,
        provider=provider,
    )
    result = gateway.generate_structured(
        prompt,
        CaseStudyEvaluation,
        book_id=str(book.id),
        user_id=str(user_id),
        temperature=0.2,
        max_tokens=1200,
    )
    eval_data = result.data

    response = CaseResponse(
        user_id=user_id,
        case_study_id=case_study.id,
        user_response=user_response.strip(),
        ai_feedback=eval_data.explanatory_feedback,
        score=eval_data.score,
        evaluation_details={
            "principles_applied": eval_data.principles_applied,
            "missed_principles": eval_data.missed_principles,
        },
    )
    db.add(response)
    db.flush()

    ensure_review_schedule(
        db,
        user_id=user_id,
        book_id=book.id,
        chapter_id=chapter.id,
        commit=False,
    )
    db.commit()
    db.refresh(response)

    return CaseResponseItem(
        id=response.id,
        case_study_id=response.case_study_id,
        user_response=response.user_response,
        ai_feedback=response.ai_feedback,
        score=response.score,
        principles_applied=eval_data.principles_applied,
        missed_principles=eval_data.missed_principles,
        created_at=response.created_at,
    )


def ensure_review_schedule(
    db: Session,
    *,
    user_id: uuid.UUID,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    lesson_id: uuid.UUID | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> ReviewSchedule:
    """Create the initial Day 1 spaced-repetition schedule for a chapter if none exists."""
    existing = db.scalar(
        select(ReviewSchedule).where(
            ReviewSchedule.user_id == user_id,
            ReviewSchedule.chapter_id == chapter_id,
        )
    )
    if existing is not None:
        return existing

    base_time = now or datetime.now(timezone.utc)
    schedule = ReviewSchedule(
        user_id=user_id,
        book_id=book_id,
        chapter_id=chapter_id,
        lesson_id=lesson_id,
        next_review_at=base_time + timedelta(days=INITIAL_REVIEW_INTERVALS[0]),
        interval_days=INITIAL_REVIEW_INTERVALS[0],
        ease_factor=2.5,
        repetitions=0,
        status="scheduled",
    )
    db.add(schedule)
    if commit:
        db.commit()
        db.refresh(schedule)
    else:
        db.flush()
    return schedule


def compute_next_schedule(
    *,
    repetitions: int,
    interval_days: int,
    ease_factor: float,
    rating: int,
    now: datetime,
) -> tuple[int, int, float, datetime]:
    """Advance spaced repetition schedule following Day 1 -> Day 3 -> Day 7 -> adaptive."""
    new_ease = max(
        1.3,
        ease_factor + (0.1 - (5 - rating) * (0.08 + (5 - rating) * 0.02)),
    )
    if rating <= 2:
        next_interval = INITIAL_REVIEW_INTERVALS[0]
        new_reps = 0
    else:
        new_reps = repetitions + 1
        if new_reps < len(INITIAL_REVIEW_INTERVALS):
            next_interval = INITIAL_REVIEW_INTERVALS[new_reps]
        else:
            next_interval = max(14, round(interval_days * new_ease))

    return new_reps, next_interval, round(new_ease, 2), now + timedelta(days=next_interval)


def _history_to_item(h: ReviewHistory) -> ReviewHistoryItem:
    return ReviewHistoryItem(
        id=h.id,
        review_schedule_id=h.review_schedule_id,
        rating=h.rating,
        notes=h.notes,
        situation_title=h.situation_title,
        situation_scenario=h.situation_scenario,
        challenge_question=h.challenge_question,
        user_response=h.user_response,
        ai_feedback=h.ai_feedback,
        score=h.score,
        interval_days_after=h.interval_days_after,
        reviewed_at=h.reviewed_at,
    )


def _schedule_to_response(
    db: Session,
    schedule: ReviewSchedule,
    *,
    now: datetime | None = None,
) -> ReviewScheduleResponse:
    ref_now = now or datetime.now(timezone.utc)
    chapter = db.scalar(select(Chapter).where(Chapter.id == schedule.chapter_id))
    history_rows = db.scalars(
        select(ReviewHistory)
        .where(ReviewHistory.review_schedule_id == schedule.id)
        .order_by(ReviewHistory.reviewed_at.desc())
    ).all()
    next_at = _as_utc(schedule.next_review_at)
    is_due = schedule.status == "scheduled" and next_at <= ref_now
    return ReviewScheduleResponse(
        id=schedule.id,
        book_id=schedule.book_id,
        chapter_id=schedule.chapter_id,
        chapter_index=chapter.chapter_index if chapter else None,
        chapter_title=chapter.title if chapter else None,
        lesson_id=schedule.lesson_id,
        next_review_at=schedule.next_review_at,
        interval_days=schedule.interval_days,
        ease_factor=schedule.ease_factor,
        repetitions=schedule.repetitions,
        status=schedule.status,
        is_due=is_due,
        has_pending_situation=schedule.pending_situation is not None,
        history=[_history_to_item(h) for h in history_rows],
    )


def get_owned_review_schedule(
    db: Session, *, schedule_id: uuid.UUID, user_id: uuid.UUID
) -> ReviewSchedule:
    schedule = db.scalar(select(ReviewSchedule).where(ReviewSchedule.id == schedule_id))
    if schedule is None:
        raise ResourceNotFoundError(f"Review schedule {schedule_id} not found.")
    if schedule.user_id != user_id:
        raise OwnershipError("You do not have permission to access this review schedule.")
    return schedule


def list_user_reviews(
    db: Session,
    *,
    user_id: uuid.UUID,
    book_id: uuid.UUID | None = None,
    due_only: bool = False,
    now: datetime | None = None,
) -> list[ReviewScheduleResponse]:
    """List spaced-repetition review schedules and their history for a user."""
    ref_now = now or datetime.now(timezone.utc)
    stmt = select(ReviewSchedule).where(ReviewSchedule.user_id == user_id)
    if book_id is not None:
        stmt = stmt.where(ReviewSchedule.book_id == book_id)
    stmt = stmt.order_by(ReviewSchedule.next_review_at.asc())
    schedules = db.scalars(stmt).all()
    results = [_schedule_to_response(db, s, now=ref_now) for s in schedules]
    if due_only:
        return [r for r in results if r.is_due]
    return results


def get_or_generate_review_situation(
    db: Session,
    *,
    schedule_id: uuid.UUID,
    user_id: uuid.UUID,
    settings: Settings,
    session_factory: sessionmaker[Session],
    provider: AIProvider | None = None,
) -> ReviewSituationResponse:
    """Return the pending review situation or generate a brand-new non-repeating one."""
    schedule = get_owned_review_schedule(db, schedule_id=schedule_id, user_id=user_id)
    chapter = db.scalar(select(Chapter).where(Chapter.id == schedule.chapter_id))
    if chapter is None:
        raise ResourceNotFoundError("Chapter not found for review schedule.")

    if schedule.pending_situation:
        p = schedule.pending_situation
        return ReviewSituationResponse(
            schedule_id=schedule.id,
            chapter_id=chapter.id,
            chapter_title=chapter.title,
            repetition_number=schedule.repetitions + 1,
            interval_days=schedule.interval_days,
            title=p["title"],
            scenario=p["scenario"],
            challenge_question=p["challenge_question"],
            key_principles_to_apply=list(p.get("key_principles_to_apply") or []),
            linked_lesson_codes=list(p.get("linked_lesson_ids") or []),
        )

    lessons_payload = _verified_lessons_payload(db, chapter.id)
    if not lessons_payload:
        raise PipelineError("Cannot generate review situation without verified lessons.")

    original_case = db.scalar(select(CaseStudy).where(CaseStudy.chapter_id == chapter.id))
    original_case_dict = (
        {
            "title": original_case.title,
            "scenario": original_case.scenario,
            "challenge_question": original_case.challenge_question,
        }
        if original_case is not None
        else None
    )

    prior_history = db.scalars(
        select(ReviewHistory)
        .where(ReviewHistory.review_schedule_id == schedule.id)
        .order_by(ReviewHistory.reviewed_at.asc())
    ).all()
    previous_situations = [
        {
            "title": h.situation_title,
            "scenario": h.situation_scenario,
            "challenge_question": h.challenge_question,
        }
        for h in prior_history
        if h.situation_scenario
    ]

    prompt = build_review_situation_prompt(
        chapter_index=chapter.chapter_index,
        chapter_title=chapter.title,
        verified_lessons=lessons_payload,
        original_case_study=original_case_dict,
        previous_situations=previous_situations,
        repetition_number=schedule.repetitions + 1,
    )
    gateway = PersistentAIGateway(
        settings=settings,
        session_factory=session_factory,
        chapter_id=chapter.id,
        provider=provider,
    )
    result = gateway.generate_structured(
        prompt,
        ReviewSituation,
        book_id=str(schedule.book_id),
        user_id=str(user_id),
        temperature=0.5,
        max_tokens=1500,
    )
    situation = result.data

    disallowed_scenarios = set()
    if original_case is not None:
        disallowed_scenarios.add(original_case.scenario.strip().lower())
    for prev in previous_situations:
        if prev.get("scenario"):
            disallowed_scenarios.add(str(prev["scenario"]).strip().lower())

    if situation.scenario.strip().lower() in disallowed_scenarios:
        raise PipelineError(
            "Generated review situation repeated an existing case study scenario."
        )

    valid_codes = {l["lesson_id"] for l in lessons_payload}
    linked_codes = [c for c in situation.linked_lesson_ids if c in valid_codes]
    if not linked_codes:
        linked_codes = [lessons_payload[0]["lesson_id"]]

    situation_dict = {
        "title": situation.title,
        "scenario": situation.scenario,
        "challenge_question": situation.challenge_question,
        "key_principles_to_apply": list(situation.key_principles_to_apply),
        "sample_response_guidance": situation.sample_response_guidance,
        "linked_lesson_ids": linked_codes,
    }
    schedule.pending_situation = situation_dict
    db.commit()

    return ReviewSituationResponse(
        schedule_id=schedule.id,
        chapter_id=chapter.id,
        chapter_title=chapter.title,
        repetition_number=schedule.repetitions + 1,
        interval_days=schedule.interval_days,
        title=situation.title,
        scenario=situation.scenario,
        challenge_question=situation.challenge_question,
        key_principles_to_apply=list(situation.key_principles_to_apply),
        linked_lesson_codes=linked_codes,
    )


def submit_review_response(
    db: Session,
    *,
    schedule_id: uuid.UUID,
    user_id: uuid.UUID,
    user_response: str,
    rating: int | None,
    settings: Settings,
    session_factory: sessionmaker[Session],
    provider: AIProvider | None = None,
    now: datetime | None = None,
) -> ReviewSubmitResponse:
    """Evaluate a user's review response, persist ReviewHistory, and advance the schedule."""
    schedule = get_owned_review_schedule(db, schedule_id=schedule_id, user_id=user_id)
    if not schedule.pending_situation:
        get_or_generate_review_situation(
            db,
            schedule_id=schedule.id,
            user_id=user_id,
            settings=settings,
            session_factory=session_factory,
            provider=provider,
        )
        db.refresh(schedule)

    situation = schedule.pending_situation
    assert situation is not None

    lessons_payload = _verified_lessons_payload(db, schedule.chapter_id)
    prompt = build_review_evaluation_prompt(
        situation=situation,
        user_response=user_response.strip(),
        verified_lessons=lessons_payload,
    )
    gateway = PersistentAIGateway(
        settings=settings,
        session_factory=session_factory,
        chapter_id=schedule.chapter_id,
        provider=provider,
    )
    result = gateway.generate_structured(
        prompt,
        ReviewEvaluation,
        book_id=str(schedule.book_id),
        user_id=str(user_id),
        temperature=0.2,
        max_tokens=1200,
    )
    eval_data = result.data

    effective_rating = rating if rating is not None else eval_data.recommended_rating
    ref_now = now or datetime.now(timezone.utc)
    new_reps, next_interval, new_ease, next_review_at = compute_next_schedule(
        repetitions=schedule.repetitions,
        interval_days=schedule.interval_days,
        ease_factor=schedule.ease_factor,
        rating=effective_rating,
        now=ref_now,
    )

    history_row = ReviewHistory(
        review_schedule_id=schedule.id,
        user_id=user_id,
        rating=effective_rating,
        notes=eval_data.explanatory_feedback,
        situation_title=situation["title"],
        situation_scenario=situation["scenario"],
        challenge_question=situation["challenge_question"],
        user_response=user_response.strip(),
        ai_feedback=eval_data.explanatory_feedback,
        score=eval_data.score,
        interval_days_after=next_interval,
        reviewed_at=ref_now,
    )
    db.add(history_row)

    schedule.repetitions = new_reps
    schedule.interval_days = next_interval
    schedule.ease_factor = new_ease
    schedule.next_review_at = next_review_at
    schedule.status = "scheduled"
    schedule.pending_situation = None

    db.commit()
    db.refresh(history_row)
    db.refresh(schedule)

    return ReviewSubmitResponse(
        schedule=_schedule_to_response(db, schedule, now=ref_now),
        history_entry=_history_to_item(history_row),
        principles_applied=eval_data.principles_applied,
        missed_principles=eval_data.missed_principles,
    )
