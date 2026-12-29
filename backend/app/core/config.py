"""Centralized configuration for LexiLight loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

from app.core.exceptions import ConfigurationError


DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[2] / "outputs"
DEFAULT_PRIVATE_STORAGE_DIR = Path(__file__).resolve().parents[2] / "private_storage"


def _parse_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"Invalid float value for {key}: {raw!r}") from exc


def _parse_int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"Invalid integer value for {key}: {raw!r}") from exc


def _parse_bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    raise ConfigurationError(f"Invalid boolean value for {key}: {raw!r}")


def _parse_csv(env: Mapping[str, str], key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    items = tuple(item.strip() for item in raw.split(",") if item.strip())
    return items or default


@dataclass(frozen=True)
class Settings:
    """Typed runtime settings for LexiLight Phase 1 & Phase 2."""

    sarvam_api_key: str = field(default="", repr=False)
    sarvam_base_url: str = "https://api.sarvam.ai/v1"
    sarvam_model: str = "sarvam-105b"
    ai_timeout_seconds: float = 60.0
    ai_max_provider_retries: int = 2
    ai_max_json_retries: int = 1
    book_spending_limit_usd: float = 2.00
    user_spending_limit_usd: float = 10.00
    sarvam_input_cost_per_1m_usd: float = 0.50
    sarvam_output_cost_per_1m_usd: float = 1.50
    log_level: str = "INFO"
    output_dir: Path = DEFAULT_OUTPUT_DIR

    # Phase 2 Backend & Storage Settings
    database_url: str = field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/lexilight",
        repr=False,
    )
    jwt_secret_key: str = field(
        default="lexilight-dev-secret-change-in-production",
        repr=False,
    )
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
    private_storage_dir: Path = DEFAULT_PRIVATE_STORAGE_DIR
    max_upload_size_mb: int = 25
    cors_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )

    # Phase 3 Celery & Redis Settings
    redis_url: str = field(default="redis://localhost:6379/0", repr=False)
    celery_broker_url: str = field(default="redis://localhost:6379/0", repr=False)
    celery_result_backend: str = field(default="redis://localhost:6379/1", repr=False)
    celery_task_always_eager: bool = False
    celery_task_time_limit: int = 600
    celery_task_soft_time_limit: int = 540
    celery_max_retries: int = 3
    celery_retry_backoff: bool = True
    celery_retry_backoff_max: int = 300
    celery_worker_concurrency: int = 2
    celery_job_stale_timeout_seconds: int = 900
    celery_broker_connection_timeout: float = 3.0
    auto_prepare_next_chapter: bool = True

    # Phase 7 Voice Teach-It-Back Settings
    sarvam_stt_url: str = "https://api.sarvam.ai/speech-to-text"
    sarvam_stt_model: str = "saarika:v2.5"
    voice_max_upload_size_mb: int = 10
    voice_max_duration_seconds: int = 300
    voice_audio_retention_hours: int = 0

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def voice_max_upload_bytes(self) -> int:
        return self.voice_max_upload_size_mb * 1024 * 1024

    def validate_for_live_ai(self) -> None:
        """Ensure required AI credentials and limits are configured before live calls."""
        if not self.sarvam_api_key or self.sarvam_api_key == "your_sarvam_api_key_here":
            raise ConfigurationError(
                "SARVAM_API_KEY is not configured. Set it in your environment or .env file."
            )
        if self.book_spending_limit_usd <= 0:
            raise ConfigurationError("BOOK_SPENDING_LIMIT_USD must be positive.")
        if self.user_spending_limit_usd <= 0:
            raise ConfigurationError("USER_SPENDING_LIMIT_USD must be positive.")

    @classmethod
    def from_env(cls, env_file: Path | str | None = None) -> Settings:
        """Load settings from optional .env file and current environment variables."""
        if env_file is not None:
            load_dotenv(dotenv_path=Path(env_file), override=False)
        else:
            for candidate in (Path(".env"), Path(__file__).resolve().parents[2] / ".env"):
                if candidate.exists():
                    load_dotenv(dotenv_path=candidate, override=False)
                    break

        env = os.environ
        raw_output_dir = env.get("LEXILIGHT_OUTPUT_DIR", "").strip()
        raw_storage_dir = env.get("PRIVATE_STORAGE_DIR", "").strip()
        return cls(
            sarvam_api_key=env.get("SARVAM_API_KEY", "").strip(),
            sarvam_base_url=env.get("SARVAM_BASE_URL", "https://api.sarvam.ai/v1").strip().rstrip("/"),
            sarvam_model=env.get("SARVAM_MODEL", "sarvam-105b").strip(),
            ai_timeout_seconds=_parse_float(env, "AI_TIMEOUT_SECONDS", 60.0),
            ai_max_provider_retries=_parse_int(env, "AI_MAX_PROVIDER_RETRIES", 2),
            ai_max_json_retries=_parse_int(env, "AI_MAX_JSON_RETRIES", 1),
            book_spending_limit_usd=_parse_float(env, "BOOK_SPENDING_LIMIT_USD", 2.00),
            user_spending_limit_usd=_parse_float(env, "USER_SPENDING_LIMIT_USD", 10.00),
            sarvam_input_cost_per_1m_usd=_parse_float(env, "SARVAM_INPUT_COST_PER_1M_USD", 0.50),
            sarvam_output_cost_per_1m_usd=_parse_float(env, "SARVAM_OUTPUT_COST_PER_1M_USD", 1.50),
            log_level=env.get("LOG_LEVEL", "INFO").strip().upper(),
            output_dir=Path(raw_output_dir) if raw_output_dir else DEFAULT_OUTPUT_DIR,
            database_url=env.get(
                "DATABASE_URL",
                "postgresql+psycopg://postgres:postgres@localhost:5432/lexilight",
            ).strip(),
            jwt_secret_key=env.get(
                "JWT_SECRET_KEY",
                "lexilight-dev-secret-change-in-production",
            ).strip(),
            jwt_algorithm=env.get("JWT_ALGORITHM", "HS256").strip(),
            jwt_expire_minutes=_parse_int(env, "JWT_EXPIRE_MINUTES", 1440),
            private_storage_dir=(
                Path(raw_storage_dir) if raw_storage_dir else DEFAULT_PRIVATE_STORAGE_DIR
            ),
            max_upload_size_mb=_parse_int(env, "MAX_UPLOAD_SIZE_MB", 25),
            cors_origins=_parse_csv(
                env,
                "CORS_ORIGINS",
                ("http://localhost:5173", "http://127.0.0.1:5173"),
            ),
            redis_url=env.get("REDIS_URL", "redis://localhost:6379/0").strip(),
            celery_broker_url=env.get(
                "CELERY_BROKER_URL",
                env.get("REDIS_URL", "redis://localhost:6379/0"),
            ).strip(),
            celery_result_backend=env.get(
                "CELERY_RESULT_BACKEND", "redis://localhost:6379/1"
            ).strip(),
            celery_task_always_eager=_parse_bool(env, "CELERY_TASK_ALWAYS_EAGER", False),
            celery_task_time_limit=_parse_int(env, "CELERY_TASK_TIME_LIMIT", 600),
            celery_task_soft_time_limit=_parse_int(env, "CELERY_TASK_SOFT_TIME_LIMIT", 540),
            celery_max_retries=_parse_int(env, "CELERY_MAX_RETRIES", 3),
            celery_retry_backoff=_parse_bool(env, "CELERY_RETRY_BACKOFF", True),
            celery_retry_backoff_max=_parse_int(env, "CELERY_RETRY_BACKOFF_MAX", 300),
            celery_worker_concurrency=_parse_int(env, "CELERY_WORKER_CONCURRENCY", 2),
            celery_job_stale_timeout_seconds=_parse_int(
                env, "CELERY_JOB_STALE_TIMEOUT_SECONDS", 900
            ),
            celery_broker_connection_timeout=float(
                env.get("CELERY_BROKER_CONNECTION_TIMEOUT", "3.0")
            ),
            auto_prepare_next_chapter=_parse_bool(env, "AUTO_PREPARE_NEXT_CHAPTER", True),
            sarvam_stt_url=env.get(
                "SARVAM_STT_URL", "https://api.sarvam.ai/speech-to-text"
            ).strip(),
            sarvam_stt_model=env.get("SARVAM_STT_MODEL", "saarika:v2.5").strip(),
            voice_max_upload_size_mb=_parse_int(env, "VOICE_MAX_UPLOAD_SIZE_MB", 10),
            voice_max_duration_seconds=_parse_int(env, "VOICE_MAX_DURATION_SECONDS", 300),
            voice_audio_retention_hours=_parse_int(env, "VOICE_AUDIO_RETENTION_HOURS", 0),
        )
