"""Phase 3 tests: Celery tasks, Redis config, sequencing, skipping ahead, failures, retries, and OCC."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.ai.providers.base import ProviderRequest
from app.ai.schemas.story import DynamicStoryState, StoryCanon
from app.core.config import Settings
from app.core.exceptions import AIProviderError, OptimisticLockError
from app.db.base import Base
from app.main import create_app
from app.models.book import Book, Chapter, Lesson
from app.models.progress import ProcessingJob
from app.models.story import StoryBible, StoryEpisode, StoryState
from app.services.pipeline_service import execute_chapter_pipeline_job
from app.services.sequencing_service import (
    JOB_STATUS_AWAITING_REVIEW,
    JOB_STATUS_COMPLETED,
    JOB_STATUS_FAILED,
    JOB_STATUS_PENDING,
    JOB_STATUS_PROCESSING,
    build_state_with_failed_recaps,
    claim_processing_job,
    commit_validated_story_state,
    recover_stale_jobs,
)
from app.worker.celery_app import reset_worker_runtime
from app.worker.tasks import (
    detect_chapters_task,
    extract_lessons_task,
    extract_pdf_task,
    generate_case_study_task,
    generate_recall_task,
    generate_story_task,
    process_book_task,
    process_chapter_task,
    validate_story_task,
    verify_lessons_task,
)
from tests.conftest import ScriptedMockProvider, create_pdf_from_pages, make_json_response
from tests.test_learning_and_pipeline import (
    _learning_payload,
    _lesson_extraction_payload,
    _lesson_semantic_payload,
)
from tests.test_phase2_api import _make_phase2_app, _register_and_headers
from tests.test_story_generation_and_verification import (
    _episode_payload,
    _semantic_fail,
    _semantic_pass,
)


@pytest.fixture(autouse=True)
def _cleanup_worker_runtime():
    yield
    reset_worker_runtime()


def _five_chapter_pdf(tmp_path: Path) -> Path:
    pages = []
    for idx in range(1, 6):
        pages.append(
            [
                f"Chapter {idx}: Habit Principle {idx}",
                f"Small consistent habits compound into remarkable results over time in chapter {idx}.",
                "Focus on systems rather than isolated goals to build lasting momentum.",
            ]
        )
    return create_pdf_from_pages(tmp_path / "five_chapters.pdf", pages, title="Five Chapter Guide")


def _chapter_aware_provider_factory(
    *,
    fail_story_for_chapters: set[int] | None = None,
    recorded_story_prompts: list[tuple[int, str]] | None = None,
):
    """Dynamic provider returning valid lessons/story/learning per chapter, or failing story for specified chapters."""
    fail_set = fail_story_for_chapters or set()

    def _detect_chapter_num(user_prompt: str) -> int:
        import re

        # Check the leading chapter header or explicit chapter_index first
        m_chap = re.search(r"(?:Extract the key lessons from Chapter|Chapter) (\d+)", user_prompt[:300])
        if m_chap:
            return int(m_chap.group(1))
        m_idx = re.search(r'"chapter_index":\s*(\d+)', user_prompt)
        if m_idx:
            return int(m_idx.group(1))
        m_lesson = re.search(r'"lesson_id":\s*"ch0?(\d+)_l\d+"', user_prompt)
        if m_lesson:
            return int(m_lesson.group(1))
        return 1

    def _handler(req: ProviderRequest, _idx: int):
        prompt = req.user_prompt
        if '"lessons"' in prompt and "Extract the key lessons" in prompt:
            ch_idx = _detect_chapter_num(prompt)
            return make_json_response(
                {
                    "chapter_title": f"Chapter {ch_idx}: Habit Principle {ch_idx}",
                    "lessons": [
                        {
                            "lesson_id": f"ch{ch_idx:02d}_l01",
                            "concept": f"Systems over Goals {ch_idx}",
                            "explanation": f"Consistent daily systems compound over time in chapter {ch_idx}.",
                            "source_quote": (
                                f"Small consistent habits compound into remarkable results over time in chapter {ch_idx}."
                            ),
                            "source_pages": [ch_idx],
                            "importance": "core",
                        }
                    ],
                }
            )
        if '"verifications"' in prompt:
            ch_idx = _detect_chapter_num(prompt)
            return make_json_response(
                {
                    "verifications": [
                        {
                            "lesson_id": f"ch{ch_idx:02d}_l01",
                            "supported": True,
                            "meaning_preserved": True,
                            "approved": True,
                            "distortion_notes": "",
                            "rationale": "Exact quote and meaning preserved.",
                            "evidence_excerpt": f"Small consistent habits compound into remarkable results over time in chapter {ch_idx}.",
                        }
                    ]
                }
            )
        if '"lesson_audits"' in prompt or '"continuity_passed"' in prompt:
            ch_idx = _detect_chapter_num(prompt)
            if ch_idx in fail_set:
                return make_json_response(_semantic_fail())
            return make_json_response(
                {
                    "overall_passed": True,
                    "continuity_passed": True,
                    "continuity_issues": [],
                    "character_consistency_notes": "Consistent.",
                    "lesson_audits": [
                        {
                            "lesson_id": f"ch{ch_idx:02d}_l01",
                            "meaningfully_taught": True,
                            "meaning_preserved": True,
                            "notes": "Well taught.",
                        }
                    ],
                    "remediation_feedback": [],
                }
            )
        if '"episode_id"' in prompt and '"narrative_text"' in prompt:
            ch_idx = _detect_chapter_num(prompt)
            if recorded_story_prompts is not None:
                recorded_story_prompts.append((ch_idx, prompt))
            passage = f"Maya paused at her desk in chapter {ch_idx}, realizing small daily systems compound quietly."
            narrative = (
                f"{passage} "
                "Arjun nodded from across the counter at The Lantern Press as rain tapped the glass. "
                "Elena reviewed the studio schedule and saw how steady habits outperformed frantic sprints."
            )
            return make_json_response(
                {
                    "episode_id": f"ep_{ch_idx:02d}",
                    "chapter_index": ch_idx,
                    "episode_title": f"Episode {ch_idx}: Steady Momentum",
                    "narrative_text": narrative,
                    "episode_summary": f"Maya applies principle {ch_idx} at the studio.",
                    "lesson_mappings": [
                        {
                            "lesson_id": f"ch{ch_idx:02d}_l01",
                            "story_passage": passage,
                            "how_lesson_is_taught": f"Maya practices principle {ch_idx} in her workflow.",
                        }
                    ],
                    "proposed_state_update": {
                        "new_events": [f"Completed chapter {ch_idx} milestone"],
                        "relationship_updates": {"maya_lin & arjun_rao": "Growing trust"},
                        "character_development_updates": {"maya_lin": f"Practicing habit {ch_idx}"},
                        "active_conflicts": [f"Studio habit {ch_idx}"],
                        "new_plot_position": f"After Chapter {ch_idx}",
                        "updated_rolling_summary": f"Maya applied principle {ch_idx} at the studio.",
                    },
                }
            )
        # Learning pack (recall + case study)
        ch_idx = _detect_chapter_num(prompt)
        lp = _learning_payload()
        for q in lp["recall_questions"]:
            q["lesson_id"] = f"ch{ch_idx:02d}_l01"
        lp["case_study"]["linked_lesson_ids"] = [f"ch{ch_idx:02d}_l01"]
        return make_json_response(lp)

    def _factory():
        return ScriptedMockProvider(handler=_handler)

    return _factory


def test_celery_individual_tasks_cover_all_stages(tmp_path: Path, sample_book_pdf: Path) -> None:
    def provider_factory():
        def _handler(req: ProviderRequest, _idx: int):
            p = req.user_prompt
            if '"lesson_audits"' in p or '"continuity_passed"' in p:
                return make_json_response(_semantic_pass())
            if '"episode_id"' in p and '"narrative_text"' in p:
                return make_json_response(_episode_payload(passage_in_text=True))
            if '"verifications"' in p:
                return make_json_response(_lesson_semantic_payload())
            if '"lessons"' in p and "Extract the key lessons" in p:
                return make_json_response(_lesson_extraction_payload())
            return make_json_response(_learning_payload())

        return ScriptedMockProvider(handler=_handler)

    app, _ = _make_phase2_app(tmp_path, provider_factory=provider_factory)
    with TestClient(app) as client:
        user_id, headers = _register_and_headers(client, "tasks@example.com", "Task User")
        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("atomic.pdf", f, "application/pdf")},
            ).json()

        book_id = book["id"]
        chapter_id = book["chapters"][0]["id"]
        session_factory = app.state.session_factory

        # Create a book processing job and run process_book_task, extract_pdf_task, detect_chapters_task
        with session_factory() as db:
            book_job = ProcessingJob(
                user_id=uuid.UUID(user_id),
                book_id=uuid.UUID(book_id),
                chapter_id=None,
                job_type="book_processing",
                status=JOB_STATUS_PENDING,
            )
            db.add(book_job)
            db.commit()
            book_job_id = str(book_job.id)

        res_book = process_book_task.delay(book_job_id, book_id).get()
        assert res_book["status"] == JOB_STATUS_COMPLETED

        res_pdf = extract_pdf_task.delay(book_job_id, book_id).get()
        assert res_pdf["total_pages"] == 6

        res_detect = detect_chapters_task.delay(book_job_id, book_id).get()
        assert res_detect["chapters_detected"] == 2

        # Extract lessons task
        res_extract = extract_lessons_task.delay(str(uuid.uuid4()), chapter_id).get()
        assert len(res_extract["lessons"]) == 1

        # Verify lessons task
        with session_factory() as db:
            lv_job = ProcessingJob(
                user_id=uuid.UUID(user_id),
                book_id=uuid.UUID(book_id),
                chapter_id=uuid.UUID(chapter_id),
                job_type="lesson_verification",
                status=JOB_STATUS_PENDING,
            )
            db.add(lv_job)
            db.commit()
            lv_job_id = str(lv_job.id)

        res_verify = verify_lessons_task.delay(lv_job_id, chapter_id).get()
        assert res_verify["verified_lessons_count"] == 1

        # Generate story + validate story tasks
        ep_dict = generate_story_task.delay(str(uuid.uuid4()), chapter_id).get()
        assert ep_dict["episode_id"] == "ep_01"
        val_dict = validate_story_task.delay(str(uuid.uuid4()), chapter_id, ep_dict).get()
        assert val_dict["passed"] is True

        # Generate recall + case study tasks
        recall_res = generate_recall_task.delay(str(uuid.uuid4()), chapter_id).get()
        assert recall_res["recall_questions_count"] == 3
        cs_res = generate_case_study_task.delay(str(uuid.uuid4()), chapter_id).get()
        assert cs_res["case_study_title"]


def test_skip_ahead_to_chapter_5_schedules_1_to_5_in_order_and_returns_lessons(
    tmp_path: Path,
) -> None:
    pdf_path = _five_chapter_pdf(tmp_path)
    recorded_story_prompts: list[tuple[int, str]] = []
    app, _ = _make_phase2_app(
        tmp_path,
        provider_factory=_chapter_aware_provider_factory(
            recorded_story_prompts=recorded_story_prompts
        ),
        auto_prepare_next_chapter=False,
    )

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "seq@example.com", "Seq User")
        with pdf_path.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("five.pdf", f, "application/pdf")},
            ).json()

        book_id = book["id"]
        chapters = book["chapters"]
        assert len(chapters) == 5
        ch5_id = chapters[4]["id"]

        # Open Chapter 5 directly first!
        open_res = client.post(
            f"/api/books/{book_id}/chapters/{ch5_id}/open",
            headers=headers,
            json={"auto_confirm_if_needed": True},
        )
        assert open_res.status_code == 200, open_res.text
        body = open_res.json()

        # Scheduled jobs cover chapters 1..5 in order
        assert len(body["scheduled_jobs"]) == 5
        # Because celery_task_always_eager=True, chapter 5's verified lessons and episode ran in order 1->2->3->4->5
        assert [c_idx for c_idx, _ in recorded_story_prompts] == [1, 2, 3, 4, 5]

        # Story states progressed cleanly from v0 -> v1 -> v2 -> v3 -> v4 -> v5
        with app.state.session_factory() as db:
            states = db.scalars(
                select(StoryState)
                .where(StoryState.book_id == uuid.UUID(book_id))
                .order_by(StoryState.version.asc())
            ).all()
            assert [s.version for s in states] == [0, 1, 2, 3, 4, 5]
            assert [s.last_validated_chapter_index for s in states] == [None, 1, 2, 3, 4, 5]

        # Reader endpoint for Chapter 5 now has validated episode and verified lessons
        reader = client.get(
            f"/api/books/{book_id}/chapters/{ch5_id}/reader",
            headers=headers,
        ).json()
        assert reader["episode"] is not None
        assert reader["episode"]["state_version_after"] == 5
        assert len(reader["verified_lessons"]) == 1


def test_failed_chapter_preserves_state_and_supplies_recap_to_next_chapter(
    tmp_path: Path,
) -> None:
    pdf_path = _five_chapter_pdf(tmp_path)
    recorded_story_prompts: list[tuple[int, str]] = []
    # Chapter 2 story validation fails, Chapters 1 and 3 pass.
    app, _ = _make_phase2_app(
        tmp_path,
        provider_factory=_chapter_aware_provider_factory(
            fail_story_for_chapters={2},
            recorded_story_prompts=recorded_story_prompts,
        ),
        auto_prepare_next_chapter=False,
    )

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "failrecap@example.com", "Recap User")
        with pdf_path.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("five.pdf", f, "application/pdf")},
            ).json()

        book_id = book["id"]
        chapters = book["chapters"]
        ch2_id = chapters[1]["id"]
        ch3_id = chapters[2]["id"]

        # Open Chapter 3 (schedules 1, 2, 3 in order)
        res = client.post(
            f"/api/books/{book_id}/chapters/{ch3_id}/open",
            headers=headers,
            json={"auto_confirm_if_needed": True},
        )
        assert res.status_code == 200

        # Chapter 2 should be in needs_human_review (awaiting_review job), with verified lessons available
        ch2_reader = client.get(
            f"/api/books/{book_id}/chapters/{ch2_id}/reader",
            headers=headers,
        ).json()
        assert ch2_reader["episode"] is None
        assert ch2_reader["fallback"] is not None
        assert ch2_reader["fallback"]["preserved_state_version"] == 1
        assert len(ch2_reader["verified_lessons"]) == 1

        # Chapter 3 should have succeeded, continuing from state v1 -> v2, with Ch2 recap in prompt
        ch3_reader = client.get(
            f"/api/books/{book_id}/chapters/{ch3_id}/reader",
            headers=headers,
        ).json()
        assert ch3_reader["episode"] is not None
        assert ch3_reader["episode"]["state_version_after"] == 2

        ch3_prompts = [p for idx, p in recorded_story_prompts if idx == 3]
        assert len(ch3_prompts) == 1
        assert "Chapter 2" in ch3_prompts[0]
        assert "verified lessons recap" in ch3_prompts[0]

        with app.state.session_factory() as db:
            states = db.scalars(
                select(StoryState)
                .where(StoryState.book_id == uuid.UUID(book_id))
                .order_by(StoryState.version.asc())
            ).all()
            # Only Ch 1 and Ch 3 committed state; Ch 2's failed episode never touched StoryState
            assert [s.version for s in states] == [0, 1, 2]
            assert [s.last_validated_chapter_index for s in states] == [None, 1, 3]


def test_auto_prepare_next_chapter_after_validation(tmp_path: Path) -> None:
    pdf_path = _five_chapter_pdf(tmp_path)
    app, _ = _make_phase2_app(
        tmp_path,
        provider_factory=_chapter_aware_provider_factory(),
        auto_prepare_next_chapter=True,
    )

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "autoprep@example.com", "AutoPrep User")
        with pdf_path.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("five.pdf", f, "application/pdf")},
            ).json()

        book_id = book["id"]
        client.put(
            f"/api/books/{book_id}/chapters/confirm",
            headers=headers,
            json={"edits": [], "confirm_all": True},
        )

        # Trigger Chapter 1; auto_prepare_next_chapter chains through confirmed chapters 1..5
        ch1_id = book["chapters"][0]["id"]
        gen = client.post(
            f"/api/books/{book_id}/chapters/{ch1_id}/generate",
            headers=headers,
            json={"auto_confirm_if_needed": False},
        )
        assert gen.status_code == 202

        jobs = client.get(f"/api/books/{book_id}/jobs", headers=headers).json()
        assert len(jobs) == 5
        assert all(j["status"] == JOB_STATUS_COMPLETED for j in jobs)


def test_idempotency_and_duplicate_job_prevention(tmp_path: Path, sample_book_pdf: Path) -> None:
    app, _ = _make_phase2_app(
        tmp_path,
        provider_factory=_chapter_aware_provider_factory(),
        celery_task_always_eager=False,
    )

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "idem@example.com", "Idem User")
        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("atomic.pdf", f, "application/pdf")},
            ).json()

        book_id = book["id"]
        ch1_id = book["chapters"][0]["id"]

        with patch("app.api.routes.chapters.process_chapter_task.delay") as mock_delay:
            first = client.post(
                f"/api/books/{book_id}/chapters/{ch1_id}/generate",
                headers={**headers, "Idempotency-Key": "req-ch1-unique"},
                json={"auto_confirm_if_needed": True},
            )
            assert first.status_code == 202
            first_id = first.json()["id"]
            assert mock_delay.call_count == 1

            # Same idempotency key returns the same job without dispatching again
            second = client.post(
                f"/api/books/{book_id}/chapters/{ch1_id}/generate",
                headers={**headers, "Idempotency-Key": "req-ch1-unique"},
                json={"auto_confirm_if_needed": True},
            )
            assert second.status_code == 202
            assert second.json()["id"] == first_id
            assert mock_delay.call_count == 1

            # Different request without idempotency key while job is active is rejected (409)
            dup = client.post(
                f"/api/books/{book_id}/chapters/{ch1_id}/generate",
                headers=headers,
                json={"auto_confirm_if_needed": True},
            )
            assert dup.status_code == 409


def test_celery_retries_on_transient_error_and_timeout_handling(
    tmp_path: Path,
) -> None:
    pdf_path = _five_chapter_pdf(tmp_path)
    attempts = {"count": 0}

    def flaky_factory():
        attempts["count"] += 1
        if attempts["count"] == 1:
            return ScriptedMockProvider([AIProviderError("Temporary 503", retryable=True)])
        return _chapter_aware_provider_factory()()

    app, settings = _make_phase2_app(
        tmp_path,
        provider_factory=flaky_factory,
        celery_max_retries=2,
        ai_max_provider_retries=0,
    )

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "retry@example.com", "Retry User")
        with pdf_path.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("five.pdf", f, "application/pdf")},
            ).json()

        book_id = book["id"]
        ch1_id = book["chapters"][0]["id"]

        res = client.post(
            f"/api/books/{book_id}/chapters/{ch1_id}/generate",
            headers=headers,
            json={"auto_confirm_if_needed": True},
        )
        assert res.status_code == 202
        job = client.get(f"/api/jobs/{res.json()['id']}", headers=headers).json()
        assert job["status"] == JOB_STATUS_COMPLETED
        assert attempts["count"] >= 2

        # Verify soft timeout marks job failed cleanly
        with app.state.session_factory() as db:
            timeout_job = ProcessingJob(
                user_id=uuid.UUID(job["user_id"]),
                book_id=uuid.UUID(book_id),
                chapter_id=uuid.UUID(ch1_id),
                job_type="chapter_episode_pipeline",
                status=JOB_STATUS_PROCESSING,
                started_at=datetime.now(timezone.utc) - timedelta(hours=2),
            )
            db.add(timeout_job)
            db.commit()
            timeout_job_id = timeout_job.id

            recovered = recover_stale_jobs(db, book_id=uuid.UUID(book_id), stale_timeout_seconds=60)
            assert recovered == 1
            refreshed = db.scalar(select(ProcessingJob).where(ProcessingJob.id == timeout_job_id))
            assert refreshed.status == JOB_STATUS_FAILED
            assert "timed out" in refreshed.error_message.lower()

        # Verify SoftTimeLimitExceeded inside Celery task marks job failed
        with app.state.session_factory() as db:
            st_job = ProcessingJob(
                user_id=uuid.UUID(job["user_id"]),
                book_id=uuid.UUID(book_id),
                chapter_id=uuid.UUID(ch1_id),
                job_type="chapter_episode_pipeline",
                status=JOB_STATUS_PENDING,
            )
            db.add(st_job)
            db.commit()
            st_job_id = str(st_job.id)

        with patch(
            "app.worker.tasks.execute_chapter_pipeline_job",
            side_effect=SoftTimeLimitExceeded(),
        ):
            with pytest.raises(SoftTimeLimitExceeded):
                process_chapter_task.apply(args=[st_job_id]).get()

        with app.state.session_factory() as db:
            st_refreshed = db.scalar(select(ProcessingJob).where(ProcessingJob.id == uuid.UUID(st_job_id)))
            assert st_refreshed.status == JOB_STATUS_FAILED
            assert st_refreshed.current_stage == "timeout"


def test_optimistic_concurrency_control_and_concurrent_job_submissions(
    tmp_path: Path, sample_book_pdf: Path
) -> None:
    app, _ = _make_phase2_app(
        tmp_path,
        provider_factory=_chapter_aware_provider_factory(),
        celery_task_always_eager=False,
    )

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "occ@example.com", "OCC User")
        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("atomic.pdf", f, "application/pdf")},
            ).json()

        book_id = uuid.UUID(book["id"])
        ch1_id = uuid.UUID(book["chapters"][0]["id"])

        # Test OCC: two workers trying to commit StoryState from expected_version=0
        with app.state.session_factory() as db1, app.state.session_factory() as db2:
            bible1 = db1.scalar(select(StoryBible).where(StoryBible.book_id == book_id))
            bible2 = db2.scalar(select(StoryBible).where(StoryBible.book_id == book_id))
            ep1 = StoryEpisode(
                book_id=book_id,
                chapter_id=ch1_id,
                story_bible_id=bible1.id,
                episode_code="ep_occ_1",
                chapter_index=1,
                episode_title="OCC 1",
                narrative_text="Narrative 1",
                episode_summary="Summary 1",
                status="validated",
            )
            db1.add(ep1)
            db1.flush()
            commit_validated_story_state(
                db1,
                bible=bible1,
                expected_version=0,
                updated_state=DynamicStoryState(version=1, current_plot_position="v1"),
                episode_row=ep1,
                chapter_index=1,
            )
            db1.commit()

            ep2 = StoryEpisode(
                book_id=book_id,
                chapter_id=ch1_id,
                story_bible_id=bible2.id,
                episode_code="ep_occ_2",
                chapter_index=1,
                episode_title="OCC 2",
                narrative_text="Narrative 2",
                episode_summary="Summary 2",
                status="validated",
            )
            db2.add(ep2)
            db2.flush()
            with pytest.raises(OptimisticLockError):
                commit_validated_story_state(
                    db2,
                    bible=bible2,
                    expected_version=0,
                    updated_state=DynamicStoryState(version=1, current_plot_position="stale"),
                    episode_row=ep2,
                    chapter_index=1,
                )
            db2.rollback()

        # Concurrent job submissions for chapter 2: only 1 active job created
        ch2_id = uuid.UUID(book["chapters"][1]["id"])
        with patch("app.api.routes.chapters.process_chapter_task.delay"):
            def _submit(_i: int):
                return client.post(
                    f"/api/books/{book_id}/chapters/{ch2_id}/open",
                    headers=headers,
                    json={"auto_confirm_if_needed": True},
                )

            with ThreadPoolExecutor(max_workers=4) as pool:
                responses = list(pool.map(_submit, range(4)))

            assert all(r.status_code == 200 for r in responses)
            jobs = client.get(f"/api/books/{book_id}/jobs", headers=headers).json()
            ch2_jobs = [j for j in jobs if j["chapter_id"] == str(ch2_id) and j["job_type"] == "chapter_episode_pipeline"]
            assert len(ch2_jobs) == 1


def test_initial_state_and_atomic_transition_rollback(tmp_path: Path, sample_book_pdf: Path) -> None:
    app, _ = _make_phase2_app(tmp_path, provider_factory=_chapter_aware_provider_factory())

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "atomic-state@example.com", "Atomic State")
        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("atomic.pdf", f, "application/pdf")},
            ).json()

        book_id = uuid.UUID(book["id"])
        chapter_id = uuid.UUID(book["chapters"][0]["id"])
        with app.state.session_factory() as db:
            bible = db.scalar(select(StoryBible).where(StoryBible.book_id == book_id))
            states = db.scalars(
                select(StoryState).where(StoryState.story_bible_id == bible.id)
            ).all()
            assert bible.state_version == 0
            assert [state.version for state in states] == [0]

            episode = StoryEpisode(
                book_id=book_id,
                chapter_id=chapter_id,
                story_bible_id=bible.id,
                episode_code="atomic-rollback",
                chapter_index=1,
                episode_title="Atomic rollback",
                status="validated",
            )
            db.add(episode)
            db.flush()
            commit_validated_story_state(
                db,
                bible=bible,
                expected_version=0,
                updated_state=DynamicStoryState(version=1, current_plot_position="v1"),
                episode_row=episode,
                chapter_index=1,
            )
            db.rollback()

            db.expire_all()
            bible = db.scalar(select(StoryBible).where(StoryBible.book_id == book_id))
            states = db.scalars(
                select(StoryState)
                .where(StoryState.story_bible_id == bible.id)
                .order_by(StoryState.version)
            ).all()
            assert bible.state_version == 0
            assert [state.version for state in states] == [0]


def test_job_claim_is_single_winner_for_duplicate_delivery(
    tmp_path: Path, sample_book_pdf: Path
) -> None:
    app, _ = _make_phase2_app(tmp_path, provider_factory=_chapter_aware_provider_factory())

    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "claim@example.com", "Claim User")
        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("claim.pdf", f, "application/pdf")},
            ).json()

        with app.state.session_factory() as db:
            book_row = db.scalar(select(Book).where(Book.id == uuid.UUID(book["id"])))
            job = ProcessingJob(
                user_id=book_row.user_id,
                book_id=uuid.UUID(book["id"]),
                chapter_id=uuid.UUID(book["chapters"][0]["id"]),
                status=JOB_STATUS_PENDING,
            )
            db.add(job)
            db.commit()
            job_id = job.id

            assert claim_processing_job(db, job_id=job_id) is True
            assert claim_processing_job(db, job_id=job_id) is False
            refreshed = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id))
            assert refreshed.status == JOB_STATUS_PROCESSING
