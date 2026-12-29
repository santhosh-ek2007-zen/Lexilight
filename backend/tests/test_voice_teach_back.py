"""Unit tests for Phase 7 Voice-Based Teach-It-Back (STT validation, Sarvam parsing, retention)."""

from __future__ import annotations

import json
import pytest
import httpx

from app.core.config import Settings
from app.core.exceptions import StorageValidationError
from app.services import stt_service
from app.services.stt_service import (
    SpeechToTextError,
    UnsupportedAudioFormatError,
    normalize_mime_type,
    transcribe_audio_sarvam,
    validate_audio_upload,
)


def _settings(**overrides) -> Settings:
    defaults = dict(
        sarvam_api_key="test-key-123",
        sarvam_stt_url="https://api.sarvam.ai/speech-to-text",
        sarvam_stt_model="saarika:v2.5",
        voice_max_upload_size_mb=10,
        voice_max_duration_seconds=300,
        voice_audio_retention_hours=0,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_normalize_mime_type_strips_codec():
    assert normalize_mime_type("audio/webm;codecs=opus") == "audio/webm"
    assert normalize_mime_type("AUDIO/WAV ") == "audio/wav"
    assert normalize_mime_type(None) == ""


def test_validate_audio_upload_accepts_supported_format():
    mime = validate_audio_upload(
        filename="teach-back.webm",
        content_type="audio/webm;codecs=opus",
        size_bytes=1024,
        duration_seconds=45.0,
        settings=_settings(),
    )
    assert mime == "audio/webm"


def test_validate_audio_upload_rejects_unsupported_format():
    with pytest.raises(UnsupportedAudioFormatError):
        validate_audio_upload(
            filename="notes.txt",
            content_type="text/plain",
            size_bytes=512,
            duration_seconds=10.0,
            settings=_settings(),
        )


def test_validate_audio_upload_rejects_oversized_file():
    with pytest.raises(StorageValidationError, match="limit"):
        validate_audio_upload(
            filename="big.webm",
            content_type="audio/webm",
            size_bytes=11 * 1024 * 1024,
            duration_seconds=60.0,
            settings=_settings(voice_max_upload_size_mb=10),
        )


def test_validate_audio_upload_rejects_over_duration():
    with pytest.raises(StorageValidationError, match="duration"):
        validate_audio_upload(
            filename="long.webm",
            content_type="audio/webm",
            size_bytes=1024,
            duration_seconds=301.0,
            settings=_settings(voice_max_duration_seconds=300),
        )


def test_transcribe_audio_sarvam_parses_transcript_and_language():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("api-subscription-key") == "test-key-123"
        return httpx.Response(
            200,
            json={
                "transcript": "Compounding small habits creates huge results over time.",
                "language_code": "en-IN",
                "request_id": "req-1",
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = transcribe_audio_sarvam(
            audio_bytes=b"fake-audio-bytes",
            filename="teach-back.webm",
            mime_type="audio/webm",
            settings=_settings(),
            http_client=client,
        )
    finally:
        client.close()

    assert result.transcript == "Compounding small habits creates huge results over time."
    assert result.language_code == "en-IN"
    assert result.raw_metadata == {"request_id": "req-1", "language_probability": None}


def test_transcribe_audio_sarvam_handles_unsupported_format_415():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(415, text="Unsupported Media Type")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(UnsupportedAudioFormatError):
            transcribe_audio_sarvam(
                audio_bytes=b"bad",
                filename="bad.webm",
                mime_type="audio/webm",
                settings=_settings(),
                http_client=client,
            )
    finally:
        client.close()


def test_transcribe_audio_sarvam_handles_empty_transcript():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"transcript": "   ", "language_code": "en-IN"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(SpeechToTextError, match="No speech"):
            transcribe_audio_sarvam(
                audio_bytes=b"silence",
                filename="silence.webm",
                mime_type="audio/webm",
                settings=_settings(),
                http_client=client,
            )
    finally:
        client.close()
