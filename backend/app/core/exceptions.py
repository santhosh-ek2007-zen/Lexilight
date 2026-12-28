"""Typed exception hierarchy for LexiLight Phase 1 & Phase 2."""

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


class AuthenticationError(LexiLightError):
    """Raised when credentials or JWT tokens are invalid."""


class ResourceNotFoundError(LexiLightError):
    """Raised when a requested resource does not exist."""


class OwnershipError(LexiLightError):
    """Raised when a user attempts to access or modify another user's resource."""


class ConflictError(LexiLightError):
    """Raised on duplicate registration or invalid concurrent state transitions."""


class OptimisticLockError(ConflictError):
    """Raised when an optimistic concurrency check fails during story state update."""


class StorageValidationError(LexiLightError):
    """Raised when an uploaded file fails type, size, or content validation."""
