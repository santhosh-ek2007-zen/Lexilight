"""Phase 2 tests for persistent AIUsageLogs and concurrency-safe budget enforcement."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import select

from app.ai.prompts.templates import PromptBundle
from app.ai.providers.base import AIProvider, ProviderRequest, ProviderResponse
from app.ai.schemas.lessons import LessonExtractionOutput
from app.core.config import Settings
from app.core.exceptions import SpendingLimitExceededError
from app.db.base import Base
from app.db.session import create_db_engine, create_session_factory
from app.models.ai_usage import AIUsageLog
from app.models.book import Book
from app.models.user import User
from app.services.budget_service import (
    PersistentAIGateway,
    get_book_spend_usd,
    get_user_spend_usd,
)
from tests.conftest import ScriptedMockProvider, make_json_response


def _sample_lesson_payload() -> dict:
    return {
        "chapter_title": "Ch 1",
        "lessons": [
            {
                "lesson_id": "ch01_l01",
                "concept": "Compounding",
                "explanation": "Small daily gains accumulate exponentially over time.",
                "source_quote": "Tiny daily improvements appear invisible on any single Tuesday.",
                "source_pages": [2],
                "importance": "core",
            }
        ],
    }


def _setup_db_with_user_and_books(tmp_path: Path, *, user_limit: float, book_limit: float):
    db_path = tmp_path / "budget_test.db"
    settings = Settings(
        sarvam_api_key="test_secret_key_12345",
        database_url=f"sqlite:///{db_path.as_posix()}",
        book_spending_limit_usd=book_limit,
        user_spending_limit_usd=user_limit,
        sarvam_input_cost_per_1m_usd=100.0,
        sarvam_output_cost_per_1m_usd=100.0,
        ai_max_provider_retries=0,
        ai_max_json_retries=0,
    )
    engine = create_db_engine(settings.database_url)
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        user = User(
            email="budget@example.com",
            full_name="Budget User",
            hashed_password="hashed_password_placeholder",
            spending_limit_usd=user_limit,
        )
        db.add(user)
        db.flush()

        book1 = Book(
            user_id=user.id,
            title="Book One",
            author="Author",
            original_filename="b1.pdf",
            storage_key="books/b1.pdf",
            file_size_bytes=1024,
            file_sha256="a" * 64,
            total_pages=5,
            empty_pages=[],
            spending_limit_usd=book_limit,
        )
        book2 = Book(
            user_id=user.id,
            title="Book Two",
            author="Author",
            original_filename="b2.pdf",
            storage_key="books/b2.pdf",
            file_size_bytes=1024,
            file_sha256="b" * 64,
            total_pages=5,
            empty_pages=[],
            spending_limit_usd=book_limit,
        )
        db.add_all([book1, book2])
        db.commit()
        user_id = user.id
        book1_id = book1.id
        book2_id = book2.id

    return settings, engine, session_factory, user_id, book1_id, book2_id


def test_ai_usage_logs_persisted_and_limits_survive_new_gateway_instances(tmp_path: Path) -> None:
    settings, engine, session_factory, user_id, book1_id, book2_id = _setup_db_with_user_and_books(
        tmp_path,
        user_limit=0.0015,
        book_limit=0.0010,
    )
    prompt = PromptBundle("lesson_extraction", "v1.2", "sys", "usr")

    try:
        # Call 1 on book1: 8 tokens * $100 / 1M = $0.0008 (< book limit $0.0010)
        gw1 = PersistentAIGateway(
            settings=settings,
            session_factory=session_factory,
            provider=ScriptedMockProvider(
                [make_json_response(_sample_lesson_payload(), prompt_tokens=5, completion_tokens=3)]
            ),
        )
        gw1.generate_structured(
            prompt, LessonExtractionOutput, book_id=str(book1_id), user_id=str(user_id)
        )

        # Verify AIUsageLog row has all mandatory fields
        with session_factory() as db:
            logs = db.scalars(select(AIUsageLog)).all()
            assert len(logs) == 1
            log = logs[0]
            assert log.user_id == user_id
            assert log.book_id == book1_id
            assert log.provider == "mock_sarvam"
            assert log.model_version == "sarvam-105b"
            assert log.prompt_version == "v1.2"
            assert log.input_tokens == 5
            assert log.output_tokens == 3
            assert pytest.approx(log.estimated_cost, rel=1e-6) == 0.0008
            assert log.latency_ms >= 0.0
            assert log.retry_count == 0
            assert log.timestamp is not None
            assert log.operation_type == "lesson_extraction"

        # Fresh gateway instance (simulating server restart) enforces persistent book limit
        gw2 = PersistentAIGateway(
            settings=settings,
            session_factory=session_factory,
            provider=ScriptedMockProvider(
                [make_json_response(_sample_lesson_payload(), prompt_tokens=3, completion_tokens=2)]
            ),
        )
        with pytest.raises(SpendingLimitExceededError, match="Book spending limit"):
            gw2.generate_structured(
                prompt, LessonExtractionOutput, book_id=str(book1_id), user_id=str(user_id)
            )

        # Book2 has $0 spend, but user already spent $0.0008 + $0.0005 = $0.0013 (or $0.0008 if blocked pre/post)
        # Another $0.0008 call on book2 exceeds user_limit ($0.0015)
        gw3 = PersistentAIGateway(
            settings=settings,
            session_factory=session_factory,
            provider=ScriptedMockProvider(
                [make_json_response(_sample_lesson_payload(), prompt_tokens=4, completion_tokens=4)]
            ),
        )
        with pytest.raises(SpendingLimitExceededError, match="User spending limit"):
            gw3.generate_structured(
                prompt, LessonExtractionOutput, book_id=str(book2_id), user_id=str(user_id)
            )
    finally:
        engine.dispose()


class _SlowMockProvider(AIProvider):
    provider_name = "mock_sarvam"

    def __init__(self, delay_seconds: float = 0.05) -> None:
        self._delay = delay_seconds

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        time.sleep(self._delay)
        return make_json_response(
            _sample_lesson_payload(), prompt_tokens=4, completion_tokens=4
        )


def test_concurrent_requests_cannot_exceed_persistent_user_budget(tmp_path: Path) -> None:
    """Two simultaneous requests for the same user serialize on the DB lock; only one succeeds."""
    # Each call costs $0.0008; user_limit is $0.0008 so only 1 call can fit.
    settings, engine, session_factory, user_id, book1_id, book2_id = _setup_db_with_user_and_books(
        tmp_path,
        user_limit=0.0008,
        book_limit=0.0050,
    )
    prompt = PromptBundle("lesson_extraction", "v1", "sys", "usr")
    barrier = threading.Barrier(2)

    def worker(book_uuid) -> str:
        gw = PersistentAIGateway(
            settings=settings,
            session_factory=session_factory,
            provider=_SlowMockProvider(delay_seconds=0.05),
        )
        barrier.wait(timeout=5)
        try:
            gw.generate_structured(
                prompt, LessonExtractionOutput, book_id=str(book_uuid), user_id=str(user_id)
            )
            return "ok"
        except SpendingLimitExceededError:
            return "limit_exceeded"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, book1_id)
            f2 = pool.submit(worker, book2_id)
            results = sorted([f1.result(timeout=10), f2.result(timeout=10)])

        assert results == ["limit_exceeded", "ok"]
        with session_factory() as db:
            assert get_user_spend_usd(db, user_id) <= 0.0008
            assert get_book_spend_usd(db, book1_id) + get_book_spend_usd(db, book2_id) <= 0.0008
    finally:
        engine.dispose()
