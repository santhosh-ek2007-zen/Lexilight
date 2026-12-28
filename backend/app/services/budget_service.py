"""Persistent AIUsageLogs budget enforcement and concurrency-safe AIGateway adapter."""

from __future__ import annotations

import threading
import time
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import TypeVar

from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.ai.gateway import AICallTelemetry, AIGateway, StructuredCallResult
from app.ai.prompts.templates import PromptBundle
from app.ai.providers.base import AIProvider, ProviderRequest, ProviderResponse
from app.ai.validators.json_validator import validate_structured_output
from app.core.config import Settings
from app.core.exceptions import (
    AIProviderError,
    AIValidationError,
    SpendingLimitExceededError,
)
from app.core.logging import get_logger
from app.models.ai_usage import AIUsageLog
from app.models.book import Book
from app.models.user import User

SchemaT = TypeVar("SchemaT", bound=BaseModel)
_LOGGER = get_logger("services.budget")
_SQLITE_LOCKS_GUARD = threading.Lock()
_SQLITE_USER_LOCKS: dict[tuple[str, uuid.UUID], threading.Lock] = {}


def _get_sqlite_user_lock(db_url: str, user_id: uuid.UUID) -> threading.Lock:
    key = (db_url, user_id)
    with _SQLITE_LOCKS_GUARD:
        lock = _SQLITE_USER_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _SQLITE_USER_LOCKS[key] = lock
        return lock


def get_user_spend_usd(db: Session, user_id: uuid.UUID) -> float:
    """Read cumulative persistent AI spend for a user from ai_usage_logs."""
    total = db.scalar(
        select(func.coalesce(func.sum(AIUsageLog.estimated_cost), 0.0)).where(
            AIUsageLog.user_id == user_id
        )
    )
    return float(total or 0.0)


def get_book_spend_usd(db: Session, book_id: uuid.UUID) -> float:
    """Read cumulative persistent AI spend for a book from ai_usage_logs."""
    total = db.scalar(
        select(func.coalesce(func.sum(AIUsageLog.estimated_cost), 0.0)).where(
            AIUsageLog.book_id == book_id
        )
    )
    return float(total or 0.0)


def get_effective_user_limit(db: Session, user_id: uuid.UUID, settings: Settings) -> float:
    limit = db.scalar(select(User.spending_limit_usd).where(User.id == user_id))
    return float(limit) if limit is not None else settings.user_spending_limit_usd


def get_effective_book_limit(db: Session, book_id: uuid.UUID, settings: Settings) -> float:
    limit = db.scalar(select(Book.spending_limit_usd).where(Book.id == book_id))
    return float(limit) if limit is not None else settings.book_spending_limit_usd


def assert_budget_available(
    db: Session,
    *,
    user_id: uuid.UUID,
    book_id: uuid.UUID,
    settings: Settings,
) -> None:
    """Pre-flight budget check backed exclusively by persistent ai_usage_logs."""
    user_limit = get_effective_user_limit(db, user_id, settings)
    user_spend = get_user_spend_usd(db, user_id)
    if user_spend + 1e-9 >= user_limit:
        raise SpendingLimitExceededError(
            f"User spending limit reached (${user_spend:.4f} >= ${user_limit:.4f})."
        )

    book_limit = get_effective_book_limit(db, book_id, settings)
    book_spend = get_book_spend_usd(db, book_id)
    if book_spend + 1e-9 >= book_limit:
        raise SpendingLimitExceededError(
            f"Book spending limit reached (${book_spend:.4f} >= ${book_limit:.4f})."
        )


def _acquire_budget_lock(db: Session, *, user_id: uuid.UUID) -> None:
    """Serialize AI budget-consuming transactions per user across concurrent requests."""
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "sqlite":
        # SQLite does not enforce row-level FOR UPDATE; upgrade transaction to IMMEDIATE write lock.
        if not db.in_transaction():
            db.execute(text("BEGIN IMMEDIATE"))
        return

    # Lock the User row with FOR UPDATE in PostgreSQL so concurrent requests for the same user
    # serialize cleanly on the database transaction, while different users execute in parallel
    # and read-only SELECTs remain unblocked under MVCC.
    db.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()


class PersistentAIGateway(AIGateway):
    """Database-backed AIGateway enforcing persistent concurrency-safe spending limits via AIUsageLogs."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        chapter_id: uuid.UUID | None = None,
        provider: AIProvider | None = None,
    ) -> None:
        super().__init__(settings=settings, provider=provider)
        self._session_factory = session_factory
        self._chapter_id = chapter_id

    def generate_structured(
        self,
        prompt: PromptBundle,
        schema_cls: type[SchemaT],
        *,
        book_id: str,
        user_id: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> StructuredCallResult[SchemaT]:
        """Execute AI call inside a DB-locked budget transaction and persist AIUsageLog."""
        user_uuid = uuid.UUID(user_id)
        book_uuid = uuid.UUID(book_id)

        call_id = str(uuid.uuid4())
        start_time = time.perf_counter()
        total_prompt_tokens = 0
        total_completion_tokens = 0
        saw_token_counts = False
        retry_count = 0
        last_model = self._settings.sarvam_model

        current_user_prompt = prompt.user_prompt
        json_retries_used = 0
        provider_retries_used = 0

        bind = self._session_factory.kw.get("bind")
        is_sqlite = bind is not None and bind.dialect.name == "sqlite"
        sqlite_lock = (
            _get_sqlite_user_lock(str(bind.url), user_uuid) if is_sqlite else nullcontext()
        )

        with sqlite_lock:
            db = self._session_factory()
            try:
                _acquire_budget_lock(db, user_id=user_uuid)

                user_limit = get_effective_user_limit(db, user_uuid, self._settings)
                book_limit = get_effective_book_limit(db, book_uuid, self._settings)
                initial_user_spend = get_user_spend_usd(db, user_uuid)
                initial_book_spend = get_book_spend_usd(db, book_uuid)

                if initial_book_spend + 1e-9 >= book_limit:
                    self._persist_log(
                        db,
                        call_id=call_id,
                        user_id=user_uuid,
                        book_id=book_uuid,
                        prompt=prompt,
                        model=last_model,
                        prompt_tokens=None,
                        completion_tokens=None,
                        estimated_cost=0.0,
                        latency_ms=(time.perf_counter() - start_time) * 1000.0,
                        retry_count=0,
                        validation_result="spending_limit_exceeded",
                        error_message=(
                            f"Book spending limit reached (${initial_book_spend:.4f} >= ${book_limit:.4f})"
                        ),
                    )
                    db.commit()
                    raise SpendingLimitExceededError(
                        f"Book spending limit reached for book_id={book_id!r}: "
                        f"${initial_book_spend:.4f} >= ${book_limit:.4f}"
                    )

                if initial_user_spend + 1e-9 >= user_limit:
                    self._persist_log(
                        db,
                        call_id=call_id,
                        user_id=user_uuid,
                        book_id=book_uuid,
                        prompt=prompt,
                        model=last_model,
                        prompt_tokens=None,
                        completion_tokens=None,
                        estimated_cost=0.0,
                        latency_ms=(time.perf_counter() - start_time) * 1000.0,
                        retry_count=0,
                        validation_result="spending_limit_exceeded",
                        error_message=(
                            f"User spending limit reached (${initial_user_spend:.4f} >= ${user_limit:.4f})"
                        ),
                    )
                    db.commit()
                    raise SpendingLimitExceededError(
                        f"User spending limit reached for user_id={user_id!r}: "
                        f"${initial_user_spend:.4f} >= ${user_limit:.4f}"
                    )

                while True:
                    running_cost = self.estimate_cost_usd(
                        total_prompt_tokens if saw_token_counts else None,
                        total_completion_tokens if saw_token_counts else None,
                    )
                    if initial_book_spend + running_cost >= book_limit:
                        err = (
                            f"Book spending limit reached for book_id={book_id!r}: "
                            f"${initial_book_spend + running_cost:.4f} >= ${book_limit:.4f}"
                        )
                        self._persist_log(
                            db,
                            call_id=call_id,
                            user_id=user_uuid,
                            book_id=book_uuid,
                            prompt=prompt,
                            model=last_model,
                            prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                            completion_tokens=total_completion_tokens if saw_token_counts else None,
                            estimated_cost=running_cost,
                            latency_ms=(time.perf_counter() - start_time) * 1000.0,
                            retry_count=retry_count,
                            validation_result="spending_limit_exceeded",
                            error_message=err,
                        )
                        db.commit()
                        raise SpendingLimitExceededError(err)

                    if initial_user_spend + running_cost >= user_limit:
                        err = (
                            f"User spending limit reached for user_id={user_id!r}: "
                            f"${initial_user_spend + running_cost:.4f} >= ${user_limit:.4f}"
                        )
                        self._persist_log(
                            db,
                            call_id=call_id,
                            user_id=user_uuid,
                            book_id=book_uuid,
                            prompt=prompt,
                            model=last_model,
                            prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                            completion_tokens=total_completion_tokens if saw_token_counts else None,
                            estimated_cost=running_cost,
                            latency_ms=(time.perf_counter() - start_time) * 1000.0,
                            retry_count=retry_count,
                            validation_result="spending_limit_exceeded",
                            error_message=err,
                        )
                        db.commit()
                        raise SpendingLimitExceededError(err)

                    req = ProviderRequest(
                        model=self._settings.sarvam_model,
                        system_prompt=prompt.system_prompt,
                        user_prompt=current_user_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        expect_json=True,
                    )

                    try:
                        response: ProviderResponse = self._provider.complete(req)
                        last_model = response.model
                        if response.prompt_tokens is not None or response.completion_tokens is not None:
                            saw_token_counts = True
                        p_tok = response.prompt_tokens or 0
                        c_tok = response.completion_tokens or 0
                        total_prompt_tokens += p_tok
                        total_completion_tokens += c_tok
                        call_cost = self.estimate_cost_usd(
                            total_prompt_tokens if saw_token_counts else None,
                            total_completion_tokens if saw_token_counts else None,
                        )
                        if initial_book_spend + call_cost > book_limit:
                            err = (
                                f"Book spending limit exceeded for book_id={book_id!r}: "
                                f"${initial_book_spend + call_cost:.4f} > ${book_limit:.4f}"
                            )
                            self._persist_log(
                                db,
                                call_id=call_id,
                                user_id=user_uuid,
                                book_id=book_uuid,
                                prompt=prompt,
                                model=last_model,
                                prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                                completion_tokens=total_completion_tokens if saw_token_counts else None,
                                estimated_cost=call_cost,
                                latency_ms=(time.perf_counter() - start_time) * 1000.0,
                                retry_count=retry_count,
                                validation_result="spending_limit_exceeded",
                                error_message=err,
                            )
                            db.commit()
                            raise SpendingLimitExceededError(err)

                        if initial_user_spend + call_cost > user_limit:
                            err = (
                                f"User spending limit exceeded for user_id={user_id!r}: "
                                f"${initial_user_spend + call_cost:.4f} > ${user_limit:.4f}"
                            )
                            self._persist_log(
                                db,
                                call_id=call_id,
                                user_id=user_uuid,
                                book_id=book_uuid,
                                prompt=prompt,
                                model=last_model,
                                prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                                completion_tokens=total_completion_tokens if saw_token_counts else None,
                                estimated_cost=call_cost,
                                latency_ms=(time.perf_counter() - start_time) * 1000.0,
                                retry_count=retry_count,
                                validation_result="spending_limit_exceeded",
                                error_message=err,
                            )
                            db.commit()
                            raise SpendingLimitExceededError(err)
                    except AIProviderError as exc:
                        if exc.retryable and provider_retries_used < self._settings.ai_max_provider_retries:
                            provider_retries_used += 1
                            retry_count += 1
                            backoff_seconds = 1.0 * (2 ** (provider_retries_used - 1))
                            time.sleep(backoff_seconds)
                            continue

                        running_cost = self.estimate_cost_usd(
                            total_prompt_tokens if saw_token_counts else None,
                            total_completion_tokens if saw_token_counts else None,
                        )
                        self._persist_log(
                            db,
                            call_id=call_id,
                            user_id=user_uuid,
                            book_id=book_uuid,
                            prompt=prompt,
                            model=last_model,
                            prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                            completion_tokens=total_completion_tokens if saw_token_counts else None,
                            estimated_cost=running_cost,
                            latency_ms=(time.perf_counter() - start_time) * 1000.0,
                            retry_count=retry_count,
                            validation_result="provider_error",
                            error_message=str(exc),
                        )
                        db.commit()
                        raise

                    try:
                        validated = validate_structured_output(response.content, schema_cls)
                        latency_ms = (time.perf_counter() - start_time) * 1000.0
                        p_final = total_prompt_tokens if saw_token_counts else None
                        c_final = total_completion_tokens if saw_token_counts else None
                        final_cost = self.estimate_cost_usd(p_final, c_final)
                        telemetry = self._persist_log(
                            db,
                            call_id=call_id,
                            user_id=user_uuid,
                            book_id=book_uuid,
                            prompt=prompt,
                            model=last_model,
                            prompt_tokens=p_final,
                            completion_tokens=c_final,
                            estimated_cost=final_cost,
                            latency_ms=latency_ms,
                            retry_count=retry_count,
                            validation_result="valid",
                            error_message=None,
                        )
                        db.commit()
                        return StructuredCallResult(data=validated, telemetry=telemetry)
                    except AIValidationError as exc:
                        if json_retries_used < self._settings.ai_max_json_retries:
                            json_retries_used += 1
                            retry_count += 1
                            current_user_prompt = (
                                f"{prompt.user_prompt}\n\n"
                                "PREVIOUS OUTPUT FAILED VALIDATION. FIX THIS ERROR AND RETURN VALID JSON ONLY:\n"
                                f"{exc}"
                            )
                            continue

                        latency_ms = (time.perf_counter() - start_time) * 1000.0
                        p_final = total_prompt_tokens if saw_token_counts else None
                        c_final = total_completion_tokens if saw_token_counts else None
                        final_cost = self.estimate_cost_usd(p_final, c_final)
                        self._persist_log(
                            db,
                            call_id=call_id,
                            user_id=user_uuid,
                            book_id=book_uuid,
                            prompt=prompt,
                            model=last_model,
                            prompt_tokens=p_final,
                            completion_tokens=c_final,
                            estimated_cost=final_cost,
                            latency_ms=latency_ms,
                            retry_count=retry_count,
                            validation_result="invalid",
                            error_message=str(exc),
                        )
                        db.commit()
                        raise
            except Exception:
                if db.in_transaction():
                    db.rollback()
                raise
            finally:
                db.close()

    def _persist_log(
        self,
        db: Session,
        *,
        call_id: str,
        user_id: uuid.UUID,
        book_id: uuid.UUID,
        prompt: PromptBundle,
        model: str,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        estimated_cost: float,
        latency_ms: float,
        retry_count: int,
        validation_result: str,
        error_message: str | None,
    ) -> AICallTelemetry:
        now = datetime.now(timezone.utc)
        book_exists = db.scalar(select(Book.id).where(Book.id == book_id)) is not None
        log_entry = AIUsageLog(
            call_id=call_id,
            user_id=user_id,
            book_id=book_id if book_exists else None,
            chapter_id=self._chapter_id if book_exists else None,
            provider=self._provider.provider_name,
            model_version=model,
            prompt_version=prompt.prompt_version,
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            estimated_cost=estimated_cost,
            latency_ms=latency_ms,
            retry_count=retry_count,
            timestamp=now,
            operation_type=prompt.operation,
            validation_result=validation_result,
            error_message=error_message,
        )
        db.add(log_entry)

        total_tokens = (
            (prompt_tokens or 0) + (completion_tokens or 0)
            if prompt_tokens is not None or completion_tokens is not None
            else None
        )
        telemetry = AICallTelemetry(
            call_id=call_id,
            timestamp=now.isoformat(),
            provider=self._provider.provider_name,
            model=model,
            prompt_version=prompt.prompt_version,
            operation=prompt.operation,
            book_id=str(book_id),
            user_id=str(user_id),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=estimated_cost,
            latency_ms=latency_ms,
            retry_count=retry_count,
            validation_result=validation_result,
            error_message=error_message,
        )
        self._telemetry.append(telemetry)
        _LOGGER.info(
            "Persisted AIUsageLog %s (%s, $%.6f)",
            prompt.operation,
            validation_result,
            estimated_cost,
        )
        return telemetry
