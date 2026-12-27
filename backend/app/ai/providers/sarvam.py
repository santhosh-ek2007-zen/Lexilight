"""Sarvam AI HTTP provider implementation."""

from __future__ import annotations

from typing import Any

import httpx

from app.ai.providers.base import AIProvider, ProviderRequest, ProviderResponse
from app.core.exceptions import AIProviderError, ConfigurationError
from app.core.logging import redact_secrets


class SarvamProvider(AIProvider):
    """HTTP client for Sarvam AI Chat Completions API."""

    provider_name = "sarvam"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.sarvam.ai/v1",
        timeout_seconds: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not api_key or api_key == "your_sarvam_api_key_here":
            raise ConfigurationError("SARVAM_API_KEY must be set to initialize SarvamProvider.")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout_seconds)

    def close(self) -> None:
        """Close the owned HTTP client if applicable."""
        if self._owns_client:
            self._client.close()

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        """Call Sarvam Chat Completions endpoint and return normalized response."""
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "api-subscription-key": self._api_key,
        }
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if request.expect_json:
            payload["response_format"] = {"type": "json_object"}
            payload["reasoning_effort"] = None

        try:
            response = self._client.post(
                url,
                headers=headers,
                json=payload,
                timeout=self._timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                f"Sarvam AI request timed out after {self._timeout_seconds}s."
            ) from exc
        except httpx.RequestError as exc:
            safe_msg = redact_secrets(str(exc), (self._api_key,))
            raise AIProviderError(f"Sarvam AI transport error: {safe_msg}") from exc

        if response.status_code >= 400:
            body_preview = redact_secrets(response.text[:400], (self._api_key,))
            is_retryable = response.status_code == 429 or response.status_code >= 500
            raise AIProviderError(
                f"Sarvam AI returned HTTP {response.status_code}: {body_preview}",
                retryable=is_retryable,
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise AIProviderError("Sarvam AI returned non-JSON HTTP response body.") from exc

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIProviderError("Sarvam AI response missing 'choices' list.")

        first_choice = choices[0] if isinstance(choices[0], dict) else {}
        finish_reason = first_choice.get("finish_reason")
        if finish_reason == "length":
            raise AIProviderError(
                "Sarvam AI response was truncated because it reached the token length limit."
            )

        message = first_choice.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise AIProviderError("Sarvam AI response missing text content in choices[0].message.")

        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return ProviderResponse(
            provider_name=self.provider_name,
            model=str(data.get("model") or request.model),
            content=content,
            prompt_tokens=_safe_int(usage.get("prompt_tokens")),
            completion_tokens=_safe_int(usage.get("completion_tokens")),
            total_tokens=_safe_int(usage.get("total_tokens")),
            raw_metadata={
                "response_id": data.get("id"),
                "finish_reason": finish_reason,
            },
        )


def _safe_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None
