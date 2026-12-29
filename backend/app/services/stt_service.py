"""Sarvam Speech-to-Text integration for Phase 7 Voice-Based Teach-It-Back."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings
from app.core.exceptions import AIProviderError, ConfigurationError, StorageValidationError
from app.core.logging import redact_secrets

SUPPORTED_AUDIO_MIME_TYPES: frozenset[str] = frozenset(
    {
        "audio/webm",
        "audio/wav",
        "audio/x-wav",
        "audio/wave",
        "audio/mpeg",
        "audio/mp3",
        "audio/ogg",
        "audio/mp4",
        "audio/m4a",
        "audio/x-m4a",
        "audio/flac",
        "audio/aac",
    }
)

SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".webm", ".wav", ".mp3", ".ogg", ".mp4", ".m4a", ".flac", ".aac"}
)


class UnsupportedAudioFormatError(StorageValidationError):
    """Raised when an uploaded audio file format is not supported."""


class SpeechToTextError(AIProviderError):
    """Raised when Sarvam speech-to-text fails or returns an invalid response."""


@dataclass(frozen=True)
class TranscriptionResult:
    """Normalized result from Sarvam Speech-to-Text."""

    transcript: str
    language_code: str | None = None
    raw_metadata: dict[str, Any] | None = None


def normalize_mime_type(content_type: str | None) -> str:
    """Strip codec parameters (e.g. 'audio/webm;codecs=opus' -> 'audio/webm')."""
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def validate_audio_upload(
    *,
    filename: str | None,
    content_type: str | None,
    size_bytes: int,
    duration_seconds: float | None,
    settings: Settings,
) -> str:
    """Validate audio format, size, and duration limits. Returns normalized MIME type."""
    normalized_mime = normalize_mime_type(content_type)
    ext = Path(filename or "").suffix.lower()

    mime_ok = normalized_mime in SUPPORTED_AUDIO_MIME_TYPES
    ext_ok = ext in SUPPORTED_AUDIO_EXTENSIONS

    if not mime_ok and not ext_ok:
        raise UnsupportedAudioFormatError(
            f"Unsupported audio format ({normalized_mime or ext or 'unknown'}). "
            "Supported formats: WebM, WAV, MP3, OGG, M4A/MP4, FLAC, AAC."
        )

    if size_bytes <= 0:
        raise StorageValidationError("Audio file is empty.")

    if size_bytes > settings.voice_max_upload_bytes:
        raise StorageValidationError(
            f"Audio file exceeds the {settings.voice_max_upload_size_mb} MB limit."
        )

    if duration_seconds is not None:
        if duration_seconds <= 0:
            raise StorageValidationError("Audio duration must be positive.")
        if duration_seconds > settings.voice_max_duration_seconds:
            raise StorageValidationError(
                f"Audio recording exceeds the {settings.voice_max_duration_seconds}s duration limit."
            )

    if normalized_mime in SUPPORTED_AUDIO_MIME_TYPES:
        return normalized_mime

    ext_to_mime = {
        ".webm": "audio/webm",
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".ogg": "audio/ogg",
        ".mp4": "audio/mp4",
        ".m4a": "audio/mp4",
        ".flac": "audio/flac",
        ".aac": "audio/aac",
    }
    return ext_to_mime.get(ext, "audio/webm")


def transcribe_audio_sarvam(
    *,
    audio_bytes: bytes,
    filename: str,
    mime_type: str,
    settings: Settings,
    language_code: str | None = None,
    http_client: httpx.Client | None = None,
) -> TranscriptionResult:
    """Send audio bytes to Sarvam Speech-to-Text API and return normalized transcript."""
    api_key = settings.sarvam_api_key
    if not api_key or api_key == "your_sarvam_api_key_here":
        raise ConfigurationError(
            "SARVAM_API_KEY is not configured. Set it in your environment or .env file."
        )

    headers = {
        "api-subscription-key": api_key,
    }
    data: dict[str, str] = {
        "model": settings.sarvam_stt_model,
    }
    if language_code:
        data["language_code"] = language_code

    files = {
        "file": (filename or "recording.webm", audio_bytes, mime_type),
    }

    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=settings.ai_timeout_seconds)
    try:
        response = client.post(
            settings.sarvam_stt_url,
            headers=headers,
            data=data,
            files=files,
            timeout=settings.ai_timeout_seconds,
        )
    except httpx.TimeoutException as exc:
        raise SpeechToTextError(
            f"Sarvam speech-to-text timed out after {settings.ai_timeout_seconds}s."
        ) from exc
    except httpx.RequestError as exc:
        safe_msg = redact_secrets(str(exc), (api_key,))
        raise SpeechToTextError(f"Sarvam speech-to-text transport error: {safe_msg}") from exc
    finally:
        if owns_client:
            client.close()

    if response.status_code == 415:
        raise UnsupportedAudioFormatError(
            "Sarvam speech-to-text rejected the audio format as unsupported."
        )

    if response.status_code >= 400:
        body_preview = redact_secrets(response.text[:400], (api_key,))
        is_retryable = response.status_code == 429 or response.status_code >= 500
        raise SpeechToTextError(
            f"Sarvam speech-to-text returned HTTP {response.status_code}: {body_preview}",
            retryable=is_retryable,
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise SpeechToTextError("Sarvam speech-to-text returned non-JSON response.") from exc

    transcript = str(payload.get("transcript") or "").strip()
    if not transcript:
        raise SpeechToTextError(
            "No speech could be transcribed from the recording. Please try speaking clearly and closer to the microphone."
        )

    detected_lang = payload.get("language_code")
    if isinstance(detected_lang, str):
        detected_lang = detected_lang.strip() or None
    else:
        detected_lang = None

    return TranscriptionResult(
        transcript=transcript,
        language_code=detected_lang,
        raw_metadata={
            "request_id": payload.get("request_id"),
            "language_probability": payload.get("language_probability"),
        },
    )
