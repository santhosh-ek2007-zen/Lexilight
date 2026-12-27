"""Centralized AI Gateway with structured validation, retries, telemetry, and spending limits."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Generic, TypeVar

from pydantic import BaseModel

from app.ai.prompts.templates import PromptBundle
from app.ai.providers.base import AIProvider, ProviderRequest, ProviderResponse
from app.ai.providers.sarvam import SarvamProvider
from app.ai.validators.json_validator import validate_structured_output
from app.core.config import Settings
from app.core.exceptions import (
    AIProviderError,
    AIValidationError,
    SpendingLimitExceededError,
)
from app.core.logging import get_logger

SchemaT = TypeVar("SchemaT", bound=BaseModel)


@dataclass(frozen=True)
class AICallTelemetry:
    """Audit record for a single logical AI gateway invocation."""

    call_id: str
    timestamp: str
    provider: str
    model: str
    prompt_version: str
    operation: str
    book_id: str
    user_id: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    estimated_cost_usd: float
    latency_ms: float
    retry_count: int
    validation_result: str
    error_message: str | None = None

    def to_dict(self) -> dict:
        return {
            "call_id": self.call_id,
            "timestamp": self.timestamp,
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "operation": self.operation,
            "book_id": self.book_id,
            "user_id": self.user_id,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "latency_ms": round(self.latency_ms, 2),
            "retry_count": self.retry_count,
            "validation_result": self.validation_result,
            "error_message": self.error_message,
        }


@dataclass
class SpendingLedger:
    """Tracks cumulative token usage and USD spend per book and per user."""

    book_limit_usd: float
    user_limit_usd: float
    book_spend_usd: dict[str, float] = field(default_factory=dict)
    user_spend_usd: dict[str, float] = field(default_factory=dict)
    book_tokens: dict[str, int] = field(default_factory=dict)
    user_tokens: dict[str, int] = field(default_factory=dict)

    def assert_within_limits(self, book_id: str, user_id: str) -> None:
        """Raise SpendingLimitExceededError if book or user budget is already reached."""
        current_book = self.book_spend_usd.get(book_id, 0.0)
        if current_book >= self.book_limit_usd:
            raise SpendingLimitExceededError(
                f"Book spending limit reached for book_id={book_id!r}: "
                f"${current_book:.4f} >= ${self.book_limit_usd:.4f}"
            )
        current_user = self.user_spend_usd.get(user_id, 0.0)
        if current_user >= self.user_limit_usd:
            raise SpendingLimitExceededError(
                f"User spending limit reached for user_id={user_id!r}: "
                f"${current_user:.4f} >= ${self.user_limit_usd:.4f}"
            )

    def record_usage(self, book_id: str, user_id: str, tokens: int, cost_usd: float) -> None:
        """Record actual usage and enforce post-call spending limits."""
        self.book_spend_usd[book_id] = self.book_spend_usd.get(book_id, 0.0) + cost_usd
        self.user_spend_usd[user_id] = self.user_spend_usd.get(user_id, 0.0) + cost_usd
        self.book_tokens[book_id] = self.book_tokens.get(book_id, 0) + tokens
        self.user_tokens[user_id] = self.user_tokens.get(user_id, 0) + tokens

        if self.book_spend_usd[book_id] > self.book_limit_usd:
            raise SpendingLimitExceededError(
                f"Book spending limit exceeded for book_id={book_id!r}: "
                f"${self.book_spend_usd[book_id]:.4f} > ${self.book_limit_usd:.4f}"
            )
        if self.user_spend_usd[user_id] > self.user_limit_usd:
            raise SpendingLimitExceededError(
                f"User spending limit exceeded for user_id={user_id!r}: "
                f"${self.user_spend_usd[user_id]:.4f} > ${self.user_limit_usd:.4f}"
            )


@dataclass(frozen=True)
class StructuredCallResult(Generic[SchemaT]):
    """Validated structured response paired with its telemetry record."""

    data: SchemaT
    telemetry: AICallTelemetry


class AIGateway:
    """Centralized gateway for all LexiLight AI calls."""

    def __init__(
        self,
        settings: Settings,
        provider: AIProvider | None = None,
        ledger: SpendingLedger | None = None,
    ) -> None:
        self._settings = settings
        if provider is None:
            settings.validate_for_live_ai()
            self._provider: AIProvider = SarvamProvider(
                api_key=settings.sarvam_api_key,
                base_url=settings.sarvam_base_url,
                timeout_seconds=settings.ai_timeout_seconds,
            )
        else:
            self._provider = provider
        self._ledger = ledger or SpendingLedger(
            book_limit_usd=settings.book_spending_limit_usd,
            user_limit_usd=settings.user_spending_limit_usd,
        )
        self._telemetry: list[AICallTelemetry] = []
        self._logger = get_logger("ai.gateway")

    @property
    def telemetry_records(self) -> list[AICallTelemetry]:
        """Return a shallow copy of recorded AI call telemetry."""
        return list(self._telemetry)

    @property
    def ledger(self) -> SpendingLedger:
        """Return the spending ledger."""
        return self._ledger

    def estimate_cost_usd(
        self,
        prompt_tokens: int | None,
        completion_tokens: int | None,
    ) -> float:
        """Estimate USD cost from token counts using configured per-1M rates."""
        in_tokens = prompt_tokens or 0
        out_tokens = completion_tokens or 0
        in_cost = (in_tokens / 1_000_000.0) * self._settings.sarvam_input_cost_per_1m_usd
        out_cost = (out_tokens / 1_000_000.0) * self._settings.sarvam_output_cost_per_1m_usd
        return in_cost + out_cost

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
        """Execute a structured JSON AI call with retries, validation, and spend tracking."""
        self._ledger.assert_within_limits(book_id=book_id, user_id=user_id)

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

        while True:
            self._ledger.assert_within_limits(book_id=book_id, user_id=user_id)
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
                attempt_tokens = (
                    response.total_tokens
                    if response.total_tokens is not None
                    else (p_tok + c_tok)
                )
                attempt_cost = self.estimate_cost_usd(response.prompt_tokens, response.completion_tokens)
                self._ledger.record_usage(
                    book_id=book_id,
                    user_id=user_id,
                    tokens=attempt_tokens,
                    cost_usd=attempt_cost,
                )
            except SpendingLimitExceededError as exc:
                self._record_telemetry(
                    call_id=call_id,
                    prompt=prompt,
                    model=last_model,
                    book_id=book_id,
                    user_id=user_id,
                    prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                    completion_tokens=total_completion_tokens if saw_token_counts else None,
                    latency_ms=(time.perf_counter() - start_time) * 1000.0,
                    retry_count=retry_count,
                    validation_result="spending_limit_exceeded",
                    error_message=str(exc),
                )
                raise
            except AIProviderError as exc:
                if exc.retryable and provider_retries_used < self._settings.ai_max_provider_retries:
                    provider_retries_used += 1
                    retry_count += 1
                    backoff_seconds = 1.0 * (2 ** (provider_retries_used - 1))
                    self._logger.warning(
                        "Transient provider error on %s; retrying (%d/%d) after %.1fs: %s",
                        prompt.operation,
                        provider_retries_used,
                        self._settings.ai_max_provider_retries,
                        backoff_seconds,
                        exc,
                    )
                    time.sleep(backoff_seconds)
                    continue
                self._record_telemetry(
                    call_id=call_id,
                    prompt=prompt,
                    model=last_model,
                    book_id=book_id,
                    user_id=user_id,
                    prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                    completion_tokens=total_completion_tokens if saw_token_counts else None,
                    latency_ms=(time.perf_counter() - start_time) * 1000.0,
                    retry_count=retry_count,
                    validation_result="provider_error",
                    error_message=str(exc),
                )
                raise

            try:
                validated = validate_structured_output(response.content, schema_cls)
                telemetry = self._record_telemetry(
                    call_id=call_id,
                    prompt=prompt,
                    model=last_model,
                    book_id=book_id,
                    user_id=user_id,
                    prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                    completion_tokens=total_completion_tokens if saw_token_counts else None,
                    latency_ms=(time.perf_counter() - start_time) * 1000.0,
                    retry_count=retry_count,
                    validation_result="valid",
                    error_message=None,
                )
                return StructuredCallResult(data=validated, telemetry=telemetry)
            except AIValidationError as exc:
                if json_retries_used < self._settings.ai_max_json_retries:
                    json_retries_used += 1
                    retry_count += 1
                    self._logger.warning(
                        "Schema validation failed on %s; retrying (%d/%d): %s",
                        prompt.operation,
                        json_retries_used,
                        self._settings.ai_max_json_retries,
                        exc,
                    )
                    current_user_prompt = (
                        f"{prompt.user_prompt}\n\n"
                        "PREVIOUS OUTPUT FAILED VALIDATION. FIX THIS ERROR AND RETURN VALID JSON ONLY:\n"
                        f"{exc}"
                    )
                    continue
                self._record_telemetry(
                    call_id=call_id,
                    prompt=prompt,
                    model=last_model,
                    book_id=book_id,
                    user_id=user_id,
                    prompt_tokens=total_prompt_tokens if saw_token_counts else None,
                    completion_tokens=total_completion_tokens if saw_token_counts else None,
                    latency_ms=(time.perf_counter() - start_time) * 1000.0,
                    retry_count=retry_count,
                    validation_result="invalid",
                    error_message=str(exc),
                )
                raise

    def _record_telemetry(
        self,
        *,
        call_id: str,
        prompt: PromptBundle,
        model: str,
        book_id: str,
        user_id: str,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        latency_ms: float,
        retry_count: int,
        validation_result: str,
        error_message: str | None,
    ) -> AICallTelemetry:
        total_tokens = (
            (prompt_tokens or 0) + (completion_tokens or 0)
            if prompt_tokens is not None or completion_tokens is not None
            else None
        )
        cost = self.estimate_cost_usd(prompt_tokens, completion_tokens)
        record = AICallTelemetry(
            call_id=call_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
            provider=self._provider.provider_name,
            model=model,
            prompt_version=prompt.prompt_version,
            operation=prompt.operation,
            book_id=book_id,
            user_id=user_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=cost,
            latency_ms=latency_ms,
            retry_count=retry_count,
            validation_result=validation_result,
            error_message=error_message,
        )
        self._telemetry.append(record)
        self._logger.info(
            "AI gateway call finished: %s (%s)",
            prompt.operation,
            validation_result,
            extra={"structured_data": record.to_dict()},
        )
        return record
