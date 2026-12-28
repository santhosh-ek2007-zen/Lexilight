"""Phase 4 tests: contextual vocabulary Redis cache, recall & case evaluation, spaced repetition, and progress."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import PipelineError
from app.db.base import Base
from app.main import create_app
from app.models.book import Book, Chapter, Lesson
from app.models.learning import CaseStudy, RecallQuestion, ReviewSchedule
from app.pipelines.learning_generation import generate_learning_pack
from app.services.learning_engine_service import (
    ensure_review_schedule,
    get_or_generate_review_situation,
    submit_review_response,
)
from app.services.vocabulary_service import build_vocab_cache_key, normalize_word
from tests.conftest import ScriptedMockProvider, make_gateway, make_json_response
from tests.test_learning_and_pipeline import _learning_payload
from tests.test_story_generation_and_verification import _verified_lessons


class InMemoryRedis:
    """Minimal in-memory Redis stub supporting get/setex for unit and API tests."""

    def __init__(self) -> None:
        self.store: dict[str, tuple[int, str]] = {}

    def get(self, name: str) -> str | None:
        item = self.store.get(name)
        return item[1] if item is not None else None

    def setex(self, name: str, time: int, value: str) -> bool:
        self.store[name] = (time, value)
        return True


def _make_phase4_app(tmp_path: Path, provider_factory=None, redis_client=None):
    db_path = tmp_path / "phase4_test.db"
    settings = Settings(
        sarvam_api_key="test_secret_key_12345",
        database_url=f"sqlite:///{db_path.as_posix()}",
        jwt_secret_key="test-jwt-secret-key-for-phase4-tests",
        private_storage_dir=tmp_path / "private_storage",
        output_dir=tmp_path / "outputs",
        celery_task_always_eager=True,
        auto_prepare_next_chapter=False,
    )
    app = create_app(settings=settings, provider_factory=provider_factory)
    if redis_client is not None:
        app.state.redis_client = redis_client
    Base.metadata.create_all(bind=app.state.engine)
    return app, settings


def _register_and_seed_chapter(app) -> tuple[str, dict[str, str], uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "learner@example.com",
                "full_name": "Learner One",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        data = reg.json()
        user_id = uuid.UUID(data["user"]["id"])
        headers = {"Authorization": f"Bearer {data['access_token']}"}

    with app.state.session_factory() as db:
        book = Book(
            user_id=user_id,
            title="Atomic Systems",
            author="Test Author",
            original_filename="atomic.pdf",
            storage_key="books/atomic.pdf",
            file_size_bytes=1024,
            file_sha256="abc123",
            total_pages=10,
            empty_pages=[],
            status="ready",
        )
        db.add(book)
        db.flush()

        chapter = Chapter(
            book_id=book.id,
            chapter_index=1,
            title="Small Habits Compound",
            start_page=1,
            end_page=5,
            confidence="high",
            detection_source="toc",
            confirmed=True,
            status="completed",
        )
        db.add(chapter)
        db.flush()

        lesson = Lesson(
            book_id=book.id,
            chapter_id=chapter.id,
            lesson_code="ch01_l01",
            concept="Systems Over Distant Goals",
            explanation="Repeatable daily systems drive compounding progress better than distant goals.",
            source_quote="Focus on the daily system you repeat rather than obsessing over a distant goal.",
            source_pages=[2],
            importance="core",
            verification_status="verified",
        )
        db.add(lesson)
        db.flush()

        q1 = RecallQuestion(
            book_id=book.id,
            chapter_id=chapter.id,
            lesson_id=lesson.id,
            question_code="ch01_q1",
            question_type="conceptual",
            question="Why do daily systems outperform distant goals?",
            expected_answer_points=["Systems drive daily compounding execution"],
            explanation_feedback="Consistent systems build compounding momentum.",
            difficulty="foundational",
        )
        db.add(q1)
        db.flush()

        cs = CaseStudy(
            book_id=book.id,
            chapter_id=chapter.id,
            title="The Overwhelmed Team Lead",
            scenario=(
                "Priya wants to write technical documentation every quarter, but postpones "
                "until the final week before release when panic sets in."
            ),
            challenge_question="How should Priya apply the chapter's system-first principle?",
            key_principles_to_apply=["Daily repeatable system", "Two-minute starting rule"],
            sample_response_guidance="Replace quarterly panic with a 10-minute post-standup habit.",
            linked_lesson_codes=["ch01_l01"],
            expected_learning_outcomes=["Design low-friction daily rituals"],
            explanatory_feedback_guidance="Check for repeatable daily triggers.",
        )
        db.add(cs)
        db.commit()

        return str(user_id), headers, book.id, chapter.id, q1.id, cs.id


def test_contextual_vocabulary_cache_identity_dimensions() -> None:
    base_kwargs = dict(
        word="Compounding,",
        paragraph="Small daily habits create compounding returns over time.",
        word_position=4,
        model_version="sarvam-105b",
        prompt_version="contextual_vocab.v1",
    )
    key_base = build_vocab_cache_key(**base_kwargs)

    # Same normalized word (case/punctuation) -> identical cache key
    assert normalize_word("  Compounding! ") == "compounding"
    assert key_base == build_vocab_cache_key(**{**base_kwargs, "word": "compounding"})

    # Changing ANY of the 5 identity dimensions produces a distinct key
    assert key_base != build_vocab_cache_key(**{**base_kwargs, "word": "returns"})
    assert key_base != build_vocab_cache_key(
        **{**base_kwargs, "paragraph": "Compounding interest grows steadily in finance."}
    )
    assert key_base != build_vocab_cache_key(**{**base_kwargs, "word_position": 2})
    assert key_base != build_vocab_cache_key(**{**base_kwargs, "model_version": "sarvam-200b"})
    assert key_base != build_vocab_cache_key(**{**base_kwargs, "prompt_version": "contextual_vocab.v2"})


def test_contextual_vocabulary_endpoint_uses_redis_cache(tmp_path: Path) -> None:
    redis_stub = InMemoryRedis()
    provider = ScriptedMockProvider(
        [
            make_json_response(
                {
                    "word": "compounding",
                    "part_of_speech": "adjective",
                    "concise_definition": "Growing exponentially by building on previous gains.",
                    "contextual_explanation": "Here, compounding describes how tiny daily habits multiply in impact over months.",
                }
            ),
            make_json_response(
                {
                    "word": "compounding",
                    "part_of_speech": "adjective",
                    "concise_definition": "Accumulating on top of prior progress.",
                    "contextual_explanation": "At position 0, it opens the sentence to emphasize cumulative growth.",
                }
            ),
        ]
    )
    app, _ = _make_phase4_app(
        tmp_path, provider_factory=lambda: provider, redis_client=redis_stub
    )
    _, headers, book_id, chapter_id, _, _ = _register_and_seed_chapter(app)

    paragraph = "Small daily habits create compounding returns over time."
    with TestClient(app) as client:
        # 1. Cache miss -> calls Sarvam
        r1 = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/vocabulary",
            headers=headers,
            json={"word": "compounding", "paragraph": paragraph, "word_position": 4},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["cache_hit"] is False
        assert d1["normalized_word"] == "compounding"
        assert "multiply" in d1["contextual_explanation"]
        assert len(provider.requests) == 1

        # 2. Same word (with punctuation/case), paragraph, position -> Redis cache hit!
        r2 = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/vocabulary",
            headers=headers,
            json={"word": "Compounding,", "paragraph": paragraph, "word_position": 4},
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["cache_hit"] is True
        assert d2["cache_key"] == d1["cache_key"]
        assert len(provider.requests) == 1  # Sarvam NOT called again

        # 3. Different word_position -> Cache miss -> calls Sarvam
        r3 = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/vocabulary",
            headers=headers,
            json={"word": "compounding", "paragraph": paragraph, "word_position": 0},
        )
        assert r3.status_code == 200
        assert r3.json()["cache_hit"] is False
        assert len(provider.requests) == 2


def test_question_generation_covers_three_question_types(test_settings) -> None:
    provider = ScriptedMockProvider([make_json_response(_learning_payload())])
    gateway = make_gateway(test_settings, provider)
    pack = generate_learning_pack(
        chapter_index=1,
        chapter_title="Small Habits Compound",
        verified_lessons=_verified_lessons(),
        gateway=gateway,
        book_id="b1",
        user_id="u1",
    )
    assert [q.question_type for q in pack.recall_questions] == [
        "conceptual",
        "application",
        "reflection",
    ]


def test_recall_and_case_study_evaluation_and_progress_distinction(tmp_path: Path) -> None:
    provider = ScriptedMockProvider(
        [
            make_json_response(
                {
                    "is_correct": True,
                    "score": 0.9,
                    "feedback": "Great answer! You correctly explained how daily systems compound.",
                    "strengths": ["Identified compounding daily execution"],
                    "missing_points": [],
                }
            ),
            make_json_response(
                {
                    "score": 0.85,
                    "explanatory_feedback": (
                        "Your plan to pair a 10-minute doc update with daily standup directly "
                        "applies the system-first principle and lowers friction."
                    ),
                    "principles_applied": ["Daily repeatable system", "Two-minute starting rule"],
                    "missed_principles": [],
                }
            ),
        ]
    )
    app, _ = _make_phase4_app(tmp_path, provider_factory=lambda: provider)
    _, headers, book_id, chapter_id, q1_id, cs_id = _register_and_seed_chapter(app)

    with TestClient(app) as client:
        # Mark chapter as read -> reading completion is 100%, but demonstrated understanding is 0%
        prog_save = client.put(
            f"/api/books/{book_id}/chapters/{chapter_id}/progress",
            headers=headers,
            json={"mode": "story", "scroll_position": 1.0, "completed": True},
        )
        assert prog_save.status_code == 200

        p_before = client.get(f"/api/progress?book_id={book_id}", headers=headers).json()
        assert p_before["chapters_read"] == 1
        assert p_before["reading_completion"]["completion_rate"] == 1.0
        assert p_before["questions_answered"] == 0
        assert p_before["case_studies_completed"] == 0
        assert p_before["demonstrated_understanding"]["understanding_rate"] == 0.0
        assert p_before["chapters"][0]["reading_completed"] is True
        assert p_before["chapters"][0]["understanding_demonstrated"] is False

        # Submit active recall answer -> evaluated against verified lessons
        rec = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/recall/{q1_id}/attempt",
            headers=headers,
            json={"user_answer": "Daily systems create compounding execution every day."},
        )
        assert rec.status_code == 201, rec.text
        rec_data = rec.json()
        assert rec_data["is_correct"] is True
        assert rec_data["score"] == 0.9
        assert "compound" in rec_data["feedback"].lower()

        # Submit case study response -> explanatory feedback returned
        case_res = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/case-study/{cs_id}/respond",
            headers=headers,
            json={"user_response": "Priya should write docs for 10 minutes right after daily standup."},
        )
        assert case_res.status_code == 201, case_res.text
        case_data = case_res.json()
        assert case_data["score"] == 0.85
        assert "system-first" in case_data["ai_feedback"].lower()
        assert "Daily repeatable system" in case_data["principles_applied"]

        # Progress now reflects demonstrated understanding
        p_after = client.get(f"/api/progress?book_id={book_id}", headers=headers).json()
        assert p_after["questions_answered"] == 1
        assert p_after["demonstrated_understanding"]["questions_correct"] == 1
        assert p_after["case_studies_completed"] == 1
        assert p_after["demonstrated_understanding"]["understanding_rate"] == 1.0
        assert p_after["chapters"][0]["understanding_demonstrated"] is True


def test_spaced_repetition_day1_day3_day7_new_situations_and_history(tmp_path: Path) -> None:
    app, settings = _make_phase4_app(tmp_path)
    user_id_str, headers, book_id, chapter_id, _, _ = _register_and_seed_chapter(app)
    user_id = uuid.UUID(user_id_str)
    base_time = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)

    with app.state.session_factory() as db:
        # 1. Initial schedule is Day 1
        schedule = ensure_review_schedule(
            db, user_id=user_id, book_id=book_id, chapter_id=chapter_id, now=base_time
        )
        assert schedule.interval_days == 1
        assert schedule.repetitions == 0
        assert schedule.next_review_at.replace(tzinfo=timezone.utc) == base_time + timedelta(days=1)

        # 2. Verify repeating the original case study scenario is rejected
        repeat_provider = ScriptedMockProvider(
            [
                make_json_response(
                    {
                        "title": "Duplicate",
                        "scenario": (
                            "Priya wants to write technical documentation every quarter, but postpones "
                            "until the final week before release when panic sets in."
                        ),
                        "challenge_question": "What should Priya do?",
                        "key_principles_to_apply": ["Daily repeatable system"],
                        "sample_response_guidance": "Do 10 minutes daily.",
                        "linked_lesson_ids": ["ch01_l01"],
                    }
                )
            ]
        )
        with pytest.raises(PipelineError, match="repeated an existing case study"):
            get_or_generate_review_situation(
                db,
                schedule_id=schedule.id,
                user_id=user_id,
                settings=settings,
                session_factory=app.state.session_factory,
                provider=repeat_provider,
            )

        # 3. Generate fresh Review #1 situation & submit -> advances Day 1 -> Day 3
        p_rev1 = ScriptedMockProvider(
            [
                make_json_response(
                    {
                        "title": "The Marathon Training Reset",
                        "scenario": (
                            "Marcus signed up for a 10K race in three months but keeps skipping "
                            "long weekend runs because his schedule feels overwhelming."
                        ),
                        "challenge_question": "How should Marcus apply the systems lesson?",
                        "key_principles_to_apply": ["Daily repeatable system"],
                        "sample_response_guidance": "Anchor a 10-minute jog right after morning coffee.",
                        "linked_lesson_ids": ["ch01_l01"],
                    }
                ),
                make_json_response(
                    {
                        "score": 0.9,
                        "recommended_rating": 4,
                        "explanatory_feedback": "Strong application of daily habit anchoring.",
                        "principles_applied": ["Daily repeatable system"],
                        "missed_principles": [],
                    }
                ),
            ]
        )
        sit1 = get_or_generate_review_situation(
            db,
            schedule_id=schedule.id,
            user_id=user_id,
            settings=settings,
            session_factory=app.state.session_factory,
            provider=p_rev1,
        )
        assert sit1.title == "The Marathon Training Reset"

        day1_time = base_time + timedelta(days=1)
        sub1 = submit_review_response(
            db,
            schedule_id=schedule.id,
            user_id=user_id,
            user_response="Marcus should run 10 minutes right after his morning coffee every day.",
            rating=None,
            settings=settings,
            session_factory=app.state.session_factory,
            provider=p_rev1,
            now=day1_time,
        )
        assert sub1.schedule.interval_days == 3
        assert sub1.schedule.repetitions == 1
        assert sub1.history_entry.interval_days_after == 3
        assert len(sub1.schedule.history) == 1

        # 4. Generate fresh Review #2 situation & submit -> advances Day 3 -> Day 7
        p_rev2 = ScriptedMockProvider(
            [
                make_json_response(
                    {
                        "title": "The Language Learner's Plateau",
                        "scenario": (
                            "Elena wants to become conversational in Spanish before her trip, "
                            "but only studies for two hours on random Sundays."
                        ),
                        "challenge_question": "How should Elena restructure her learning?",
                        "key_principles_to_apply": ["Daily repeatable system"],
                        "sample_response_guidance": "Practice 10 minutes every morning during breakfast.",
                        "linked_lesson_ids": ["ch01_l01"],
                    }
                ),
                make_json_response(
                    {
                        "score": 0.95,
                        "recommended_rating": 5,
                        "explanatory_feedback": "Excellent shift from sporadic cramming to daily system.",
                        "principles_applied": ["Daily repeatable system"],
                        "missed_principles": [],
                    }
                ),
            ]
        )
        sit2 = get_or_generate_review_situation(
            db,
            schedule_id=schedule.id,
            user_id=user_id,
            settings=settings,
            session_factory=app.state.session_factory,
            provider=p_rev2,
        )
        assert sit2.scenario != sit1.scenario

        day3_time = day1_time + timedelta(days=3)
        sub2 = submit_review_response(
            db,
            schedule_id=schedule.id,
            user_id=user_id,
            user_response="Elena should practice 10 minutes every morning with breakfast.",
            rating=5,
            settings=settings,
            session_factory=app.state.session_factory,
            provider=p_rev2,
            now=day3_time,
        )
        assert sub2.schedule.interval_days == 7
        assert sub2.schedule.repetitions == 2
        assert len(sub2.schedule.history) == 2

        # 5. Low rating resets interval back to Day 1
        p_rev3 = ScriptedMockProvider(
            [
                make_json_response(
                    {
                        "title": "The Budget Tracking Dilemma",
                        "scenario": (
                            "Devon wants to save $5,000 this year but avoids checking expenses "
                            "until the end of each month when surprises happen."
                        ),
                        "challenge_question": "What daily system would help Devon?",
                        "key_principles_to_apply": ["Daily repeatable system"],
                        "sample_response_guidance": "Log expenses for 2 minutes each evening.",
                        "linked_lesson_ids": ["ch01_l01"],
                    }
                ),
                make_json_response(
                    {
                        "score": 0.3,
                        "recommended_rating": 2,
                        "explanatory_feedback": "Try focusing on a tiny daily check-in rather than monthly goals.",
                        "principles_applied": [],
                        "missed_principles": ["Daily repeatable system"],
                    }
                ),
            ]
        )
        sub3 = submit_review_response(
            db,
            schedule_id=schedule.id,
            user_id=user_id,
            user_response="Devon should just set a stricter yearly savings target.",
            rating=2,
            settings=settings,
            session_factory=app.state.session_factory,
            provider=p_rev3,
            now=day3_time + timedelta(days=7),
        )
        assert sub3.schedule.interval_days == 1
        assert sub3.schedule.repetitions == 0
        assert len(sub3.schedule.history) == 3

    # Verify /api/reviews and /api/progress report the persisted history
    with TestClient(app) as client:
        revs = client.get("/api/reviews", headers=headers)
        assert revs.status_code == 200
        rev_list = revs.json()
        assert len(rev_list) == 1
        assert len(rev_list[0]["history"]) == 3

        prog = client.get(f"/api/progress?book_id={book_id}", headers=headers)
        assert prog.status_code == 200
        assert prog.json()["reviews_completed"] == 3
