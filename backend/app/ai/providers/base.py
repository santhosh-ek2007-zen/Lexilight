"""Abstract provider interface and request/response data contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ProviderRequest:
    """Normalized AI completion request."""

    model: str
    system_prompt: str
    user_prompt: str
    temperature: float = 0.3
    max_tokens: int = 4096
    expect_json: bool = True


@dataclass(frozen=True)
class ProviderResponse:
    """Normalized AI completion response with usage metrics."""

    provider_name: str
    model: str
    content: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    raw_metadata: dict = field(default_factory=dict)


class AIProvider(ABC):
    """Base contract for pluggable LLM providers."""

    provider_name: str

    @abstractmethod
    def complete(self, request: ProviderRequest) -> ProviderResponse:
        """Execute a synchronous chat completion request."""
