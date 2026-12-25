"""Structured logging with automatic secret redaction for LexiLight."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any


_SECRET_PATTERNS = [
    re.compile(r"(api-subscription-key\s*[:=]\s*)([^\s,;\"']+)", re.IGNORECASE),
    re.compile(r"(authorization\s*[:=]\s*bearer\s+)([^\s,;\"']+)", re.IGNORECASE),
    re.compile(r"(SARVAM_API_KEY\s*[:=]\s*)([^\s,;\"']+)", re.IGNORECASE),
]


def redact_secrets(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Redact known API key patterns and explicit secret values from log strings."""
    sanitized = text
    for pattern in _SECRET_PATTERNS:
        sanitized = pattern.sub(r"\1[REDACTED]", sanitized)
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


class SecretRedactingFilter(logging.Filter):
    """Logging filter that strips secrets from log messages and structured extras."""

    def __init__(self, secrets_to_mask: tuple[str, ...] = ()) -> None:
        super().__init__()
        self._secrets = tuple(s for s in secrets_to_mask if s)

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg, self._secrets)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(arg, self._secrets) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v, self._secrets) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        extra_data = getattr(record, "structured_data", None)
        if isinstance(extra_data, dict):
            record.structured_data = {
                k: "[REDACTED]" if "key" in k.lower() or "secret" in k.lower() or "token_auth" in k.lower()
                else (redact_secrets(v, self._secrets) if isinstance(v, str) else v)
                for k, v in extra_data.items()
            }
        return True


class StructuredJSONFormatter(logging.Formatter):
    """Formats logs as single-line JSON with timestamp, level, logger, and extra context."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        structured_data = getattr(record, "structured_data", None)
        if isinstance(structured_data, dict):
            payload.update(structured_data)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO", secrets_to_mask: tuple[str, ...] = ()) -> logging.Logger:
    """Configure root LexiLight logger with structured JSON output and secret redaction."""
    root_logger = logging.getLogger("lexilight")
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    root_logger.propagate = False

    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    handler = logging.StreamHandler()
    handler.setFormatter(StructuredJSONFormatter())
    handler.addFilter(SecretRedactingFilter(secrets_to_mask=secrets_to_mask))
    root_logger.addHandler(handler)
    return root_logger


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced child logger under lexilight."""
    if name.startswith("lexilight."):
        return logging.getLogger(name)
    return logging.getLogger(f"lexilight.{name}")
