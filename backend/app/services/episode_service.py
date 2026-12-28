"""Episode, verified lesson fallback, learning pack, and job status retrieval services."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ConflictError, OwnershipError, ResourceNotFoundError
from app.models.book import Book, Chapter, Lesson
from app.models.learning import (
    CaseResponse,
    CaseStudy,
    RecallAttempt,
    RecallQuestion,
)
from app.models.progress import ProcessingJob, ReadingProgress
from app.models.story import StoryEpisode, StoryLessonLink, StoryState
from app.schemas.episode import (
    ChapterOpenResponse,
    ChapterReaderResponse,
    LessonResponse,
    StoryEpisodeResponse,
    StoryLessonLinkResponse,
    VerifiedLessonFallbackResponse,
)
from app.schemas.job import ProcessingJobResponse
from app.schemas.learning import (
    CaseResponseItem,
    CaseStudyResponse,
    LearningPackResponse,
    RecallAttemptResponse,
    RecallQuestionResponse,
)
from app.schemas.progress import ReadingProgressResponse
from app.services.chapter_service import get_owned_chapter
from app.services.sequencing_service import (
    ACTIVE_JOB_STATUSES,
    JOB_STATUS_PENDING,
    plan_chapter_sequence,
)


def _lesson_to_response(lesson: Lesson) -> LessonResponse:
    return LessonResponse(
        id=lesson.id,
        lesson_code=lesson.lesson_code,
        concept=lesson.concept,
        explanation=lesson.explanation,
        source_quote=lesson.source_quote,
        source_pages=list(lesson.source_pages or []),
        importance=lesson.importance,
        verification_status=lesson.verification_status,
    )


def _job_to_response(job: ProcessingJob) -> ProcessingJobResponse:
    return ProcessingJobResponse(
        id=job.id,
        user_id=job.user_id,
        book_id=job.book_id,
        chapter_id=job.chapter_id,
        celery_task_id=job.celery_task_id,
        idempotency_key=job.idempotency_key,
        job_type=job.job_type,
        status=job.status,
        current_stage=job.current_stage,
        retry_count=job.retry_count,
        max_retries=job.max_retries,
        error_message=job.error_message,
        result_summary=job.result_summary,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def create_episode_job(
    db: Session,
    *,
    book: Book,
    chapter: Chapter,
    user_id: uuid.UUID,
    auto_confirm_if_needed: bool = False,
    idempotency_key: str | None = None,
    max_retries: int = 3,
) -> ProcessingJob:
    """Create a pending ProcessingJob after validating confirmation and active job state."""
    if not chapter.confirmed:
        if auto_confirm_if_needed:
            chapter.confirmed = True
        else:
            raise ConflictError(
                "Chapter boundaries must be confirmed before generating an episode."
            )

    if idempotency_key:
        existing_by_key = db.scalar(
            select(ProcessingJob).where(ProcessingJob.idempotency_key == idempotency_key)
        )
        if existing_by_key is not None and existing_by_key.status != "failed":
            return existing_by_key

    existing_active = db.scalar(
        select(ProcessingJob).where(
            ProcessingJob.chapter_id == chapter.id,
            ProcessingJob.job_type == "chapter_episode_pipeline",
            ProcessingJob.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if existing_active is not None:
        raise ConflictError("An episode generation job is already running for this chapter.")

    job = ProcessingJob(
        user_id=user_id,
        book_id=book.id,
        chapter_id=chapter.id,
        idempotency_key=idempotency_key,
        job_type="chapter_episode_pipeline",
        status=JOB_STATUS_PENDING,
        current_stage="pending",
        retry_count=0,
        max_retries=max_retries,
    )
    db.add(job)
    chapter.status = "processing"
    db.commit()
    db.refresh(job)
    return job


def get_job_owned(db: Session, *, job_id: uuid.UUID, user_id: uuid.UUID) -> ProcessingJobResponse:
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
    if job is None:
        raise ResourceNotFoundError(f"Processing job {job_id} not found.")
    if job.user_id != user_id:
        raise OwnershipError("You do not have permission to view this processing job.")
    return _job_to_response(job)


def list_book_jobs(
    db: Session, *, book_id: uuid.UUID, user_id: uuid.UUID
) -> list[ProcessingJobResponse]:
    from app.services.book_service import get_owned_book

    book = get_owned_book(db, book_id=book_id, user_id=user_id)
    jobs = db.scalars(
        select(ProcessingJob)
        .where(ProcessingJob.book_id == book.id)
        .order_by(ProcessingJob.created_at.desc())
    ).all()
    return [_job_to_response(j) for j in jobs]


def get_latest_chapter_job(
    db: Session, *, book_id: uuid.UUID, chapter_id: uuid.UUID, user_id: uuid.UUID
) -> ProcessingJobResponse:
    _, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.chapter_id == chapter.id)
        .order_by(ProcessingJob.created_at.desc())
        .limit(1)
    )
    if job is None:
        raise ResourceNotFoundError("No processing job found for this chapter.")
    return get_job_owned(db, job_id=job.id, user_id=user_id)


def get_validated_episode(
    db: Session, *, book_id: uuid.UUID, chapter_id: uuid.UUID, user_id: uuid.UUID
) -> StoryEpisodeResponse:
    """Return the validated story episode and its verified lesson mappings."""
    _, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    episode = db.scalar(
        select(StoryEpisode)
        .where(
            StoryEpisode.chapter_id == chapter.id,
            StoryEpisode.status == "validated",
        )
        .order_by(StoryEpisode.created_at.desc())
        .limit(1)
    )
    if episode is None:
        raise ResourceNotFoundError(
            "No validated story episode is available for this chapter."
        )

    verified_lessons = db.scalars(
        select(Lesson).where(
            Lesson.chapter_id == chapter.id,
            Lesson.verification_status == "verified",
        )
    ).all()
    links = db.scalars(
        select(StoryLessonLink).where(StoryLessonLink.story_episode_id == episode.id)
    ).all()
    lessons_by_id = {l.id: l for l in verified_lessons}

    link_responses: list[StoryLessonLinkResponse] = []
    for link in links:
        lesson = lessons_by_id.get(link.lesson_id)
        if lesson is not None:
            link_responses.append(
                StoryLessonLinkResponse(
                    lesson_id=lesson.id,
                    lesson_code=lesson.lesson_code,
                    concept=lesson.concept,
                    story_passage=link.story_passage,
                    how_lesson_is_taught=link.how_lesson_is_taught,
                    source_quote=lesson.source_quote,
                    source_pages=list(lesson.source_pages or []),
                )
            )

    return StoryEpisodeResponse(
        id=episode.id,
        book_id=episode.book_id,
        chapter_id=episode.chapter_id,
        chapter_index=episode.chapter_index,
        episode_code=episode.episode_code,
        episode_title=episode.episode_title,
        narrative_text=episode.narrative_text,
        episode_summary=episode.episode_summary,
        status=episode.status,
        attempts_used=episode.attempts_used,
        state_version_after=episode.state_version_after,
        lesson_links=link_responses,
        verified_lessons=[_lesson_to_response(l) for l in verified_lessons],
        created_at=episode.created_at,
    )


def get_verified_lesson_fallback(
    db: Session, *, book_id: uuid.UUID, chapter_id: uuid.UUID, user_id: uuid.UUID
) -> VerifiedLessonFallbackResponse:
    """Return verified lessons and fallback metadata when story generation failed or for direct study."""
    book, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    verified_lessons = db.scalars(
        select(Lesson).where(
            Lesson.chapter_id == chapter.id,
            Lesson.verification_status == "verified",
        )
    ).all()
    if not verified_lessons:
        raise ResourceNotFoundError(
            "No verified lessons are available yet for this chapter."
        )

    fallback_ep = db.scalar(
        select(StoryEpisode)
        .where(
            StoryEpisode.chapter_id == chapter.id,
            StoryEpisode.status == "needs_human_review",
        )
        .order_by(StoryEpisode.created_at.desc())
        .limit(1)
    )
    latest_state = db.scalar(
        select(StoryState)
        .where(StoryState.book_id == book.id)
        .order_by(StoryState.version.desc())
        .limit(1)
    )
    preserved_version = latest_state.version if latest_state is not None else 0

    if fallback_ep is not None and fallback_ep.fallback_data:
        fb = fallback_ep.fallback_data
        return VerifiedLessonFallbackResponse(
            chapter_id=chapter.id,
            chapter_index=chapter.chapter_index,
            chapter_title=chapter.title,
            status="needs_human_review",
            human_review_required=True,
            message=str(
                fb.get(
                    "message",
                    "Story generation could not pass validation. Verified lessons are shown below.",
                )
            ),
            preserved_state_version=int(fb.get("preserved_state_version", preserved_version)),
            failure_reasons=list(fb.get("failure_reasons", [])),
            verified_lessons=[_lesson_to_response(l) for l in verified_lessons],
        )

    return VerifiedLessonFallbackResponse(
        chapter_id=chapter.id,
        chapter_index=chapter.chapter_index,
        chapter_title=chapter.title,
        status=chapter.status,
        human_review_required=chapter.status == "needs_human_review",
        message="Verified lessons and source quotes extracted from this chapter.",
        preserved_state_version=preserved_version,
        failure_reasons=[],
        verified_lessons=[_lesson_to_response(l) for l in verified_lessons],
    )


def get_learning_pack(
    db: Session, *, book_id: uuid.UUID, chapter_id: uuid.UUID, user_id: uuid.UUID
) -> LearningPackResponse:
    """Return recall questions and case study for an owned chapter."""
    _, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    questions = db.scalars(
        select(RecallQuestion)
        .where(RecallQuestion.chapter_id == chapter.id)
        .order_by(RecallQuestion.question_code)
    ).all()
    case_study = db.scalar(
        select(CaseStudy).where(CaseStudy.chapter_id == chapter.id).limit(1)
    )
    if not questions and case_study is None:
        raise ResourceNotFoundError(
            "Learning pack has not been generated for this chapter yet."
        )

    return LearningPackResponse(
        chapter_id=chapter.id,
        chapter_index=chapter.chapter_index,
        recall_questions=[
            RecallQuestionResponse(
                id=q.id,
                question_code=q.question_code,
                question_type=q.question_type
                or {
                    "foundational": "conceptual",
                    "applied": "application",
                    "synthesis": "reflection",
                }.get(q.difficulty, "conceptual"),
                lesson_id=q.lesson_id,
                question=q.question,
                expected_answer_points=list(q.expected_answer_points or []),
                explanation_feedback=q.explanation_feedback,
                difficulty=q.difficulty,
            )
            for q in questions
        ],
        case_study=(
            CaseStudyResponse(
                id=case_study.id,
                title=case_study.title,
                scenario=case_study.scenario,
                challenge_question=case_study.challenge_question,
                key_principles_to_apply=list(case_study.key_principles_to_apply or []),
                sample_response_guidance=case_study.sample_response_guidance,
                linked_lesson_codes=list(case_study.linked_lesson_codes or []),
                expected_learning_outcomes=list(case_study.expected_learning_outcomes or []),
                explanatory_feedback_guidance=case_study.explanatory_feedback_guidance,
            )
            if case_study is not None
            else None
        ),
    )


def submit_recall_attempt(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    question_id: uuid.UUID,
    user_id: uuid.UUID,
    user_answer: str,
) -> RecallAttemptResponse:
    _, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    question = db.scalar(
        select(RecallQuestion).where(
            RecallQuestion.id == question_id,
            RecallQuestion.chapter_id == chapter.id,
        )
    )
    if question is None:
        raise ResourceNotFoundError("Recall question not found for this chapter.")

    attempt = RecallAttempt(
        user_id=user_id,
        recall_question_id=question.id,
        user_answer=user_answer.strip(),
        feedback=question.explanation_feedback,
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return RecallAttemptResponse(
        id=attempt.id,
        recall_question_id=attempt.recall_question_id,
        user_answer=attempt.user_answer,
        feedback=attempt.feedback,
        created_at=attempt.created_at,
    )


def submit_case_response(
    db: Session,
    *,
    book_id: uuid.UUID,
    chapter_id: uuid.UUID,
    case_study_id: uuid.UUID,
    user_id: uuid.UUID,
    user_response: str,
) -> CaseResponseItem:
    _, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    case_study = db.scalar(
        select(CaseStudy).where(
            CaseStudy.id == case_study_id,
            CaseStudy.chapter_id == chapter.id,
        )
    )
    if case_study is None:
        raise ResourceNotFoundError("Case study not found for this chapter.")

    response = CaseResponse(
        user_id=user_id,
        case_study_id=case_study.id,
        user_response=user_response.strip(),
        ai_feedback=case_study.sample_response_guidance,
    )
    db.add(response)
    db.commit()
    db.refresh(response)
    return CaseResponseItem(
        id=response.id,
        case_study_id=response.case_study_id,
        user_response=response.user_response,
        ai_feedback=response.ai_feedback,
        created_at=response.created_at,
    )


def get_chapter_reader_payload(
    db: Session, *, book_id: uuid.UUID, chapter_id: uuid.UUID, user_id: uuid.UUID
) -> ChapterReaderResponse:
    """Assemble combined reader payload (episode OR verified lesson fallback + learning + progress)."""
    book, chapter = get_owned_chapter(db, book_id=book_id, chapter_id=chapter_id, user_id=user_id)
    verified_lessons = db.scalars(
        select(Lesson).where(
            Lesson.chapter_id == chapter.id,
            Lesson.verification_status == "verified",
        )
    ).all()

    episode_resp: StoryEpisodeResponse | None = None
    fallback_resp: VerifiedLessonFallbackResponse | None = None
    try:
        episode_resp = get_validated_episode(
            db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
        )
    except ResourceNotFoundError:
        if verified_lessons:
            fallback_resp = get_verified_lesson_fallback(
                db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
            )

    learning_resp: LearningPackResponse | None = None
    try:
        learning_resp = get_learning_pack(
            db, book_id=book_id, chapter_id=chapter_id, user_id=user_id
        )
    except ResourceNotFoundError:
        pass

    progress = db.scalar(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user_id,
            ReadingProgress.chapter_id == chapter.id,
        )
    )
    progress_resp = (
        ReadingProgressResponse(
            id=progress.id,
            book_id=progress.book_id,
            chapter_id=progress.chapter_id,
            mode=progress.mode,
            scroll_position=progress.scroll_position,
            completed=progress.completed,
            last_read_at=progress.last_read_at,
        )
        if progress is not None
        else None
    )

    return ChapterReaderResponse(
        book_id=book.id,
        book_title=book.title,
        chapter_id=chapter.id,
        chapter_index=chapter.chapter_index,
        chapter_title=chapter.title,
        start_page=chapter.start_page,
        end_page=chapter.end_page,
        chapter_status=chapter.status,
        episode=episode_resp,
        fallback=fallback_resp,
        verified_lessons=[_lesson_to_response(l) for l in verified_lessons],
        learning_pack=learning_resp,
        reading_progress=progress_resp,
    )


def open_chapter_and_schedule(
    db: Session,
    *,
    book: Book,
    chapter: Chapter,
    user_id: uuid.UUID,
    settings: Settings,
    auto_confirm_if_needed: bool = False,
    force_regenerate: bool = False,
    idempotency_key: str | None = None,
) -> tuple[ChapterOpenResponse, uuid.UUID | None, uuid.UUID | None]:
    """Open chapter N: return available verified lessons/reader immediately and plan 1..N."""
    scheduled_jobs, dispatch_job, lesson_job = plan_chapter_sequence(
        db,
        book=book,
        target_chapter=chapter,
        user_id=user_id,
        settings=settings,
        auto_confirm_if_needed=auto_confirm_if_needed,
        force_regenerate=force_regenerate,
        idempotency_key=idempotency_key,
    )
    reader_payload = get_chapter_reader_payload(
        db, book_id=book.id, chapter_id=chapter.id, user_id=user_id
    )
    active_for_target = next(
        (j for j in scheduled_jobs if j.chapter_id == chapter.id),
        None,
    )
    response = ChapterOpenResponse(
        reader=reader_payload,
        scheduled_jobs=[_job_to_response(j) for j in scheduled_jobs],
        active_job=_job_to_response(active_for_target) if active_for_target else None,
        lesson_job=_job_to_response(lesson_job) if lesson_job else None,
    )
    return (
        response,
        dispatch_job.id if dispatch_job else None,
        lesson_job.id if lesson_job else None,
    )
