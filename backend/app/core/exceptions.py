"""Typed exception hierarchy for LexiLight Phase 1 pipelines."""

from __future__ import annotations


class LexiLightError(Exception):
    """Base exception for all LexiLight domain and pipeline errors."""


class ConfigurationError(LexiLightError):
    """Raised when required configuration or API credentials are missing or invalid."""


class PDFExtractionError(LexiLightError):
    """Raised when a PDF cannot be opened, parsed, or yields unusable structure."""


class ChapterDetectionError(LexiLightError):
    """Raised when chapter detection or manual chapter boundary edits are invalid."""


class AIProviderError(LexiLightError):
    """Raised when the upstream AI provider returns an HTTP, timeout, or transport error."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class AIValidationError(LexiLightError):
    """Raised when AI output fails JSON parsing or strict schema validation."""


class SpendingLimitExceededError(LexiLightError):
    """Raised when a book or user spending limit would be exceeded."""


class PipelineError(LexiLightError):
    """Raised when a pipeline stage cannot safely proceed."""
