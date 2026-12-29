"""Celery application factory and worker runtime context."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from celery import Celery
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.base import AIProvider
from app.core.config import Settings
from app.core.logging import configure_logging
from app.db.session import create_db_engine, create_session_factory
from app.storage.local import PrivateLocalStorage


@dataclass
class WorkerRuntime:
    """Dependencies injected into Celery tasks (defaults to env-based production config)."""

    settings: Settings
    session_factory: sessionmaker[Session]
    storage: PrivateLocalStorage
    provider_factory: Callable[[], AIProvider] | None = None


_runtime: WorkerRuntime | None = None


def configure_worker_runtime(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    storage: PrivateLocalStorage | None = None,
    provider_factory: Callable[[], AIProvider] | None = None,
) -> WorkerRuntime:
    """Configure or override the worker runtime (used by FastAPI startup and tests)."""
    global _runtime
    resolved_settings = settings or Settings.from_env()
    if session_factory is None:
        engine = create_db_engine(resolved_settings.database_url)
        session_factory = create_session_factory(engine)
    if storage is None:
        storage = PrivateLocalStorage(
            base_dir=resolved_settings.private_storage_dir,
            max_upload_bytes=resolved_settings.max_upload_bytes,
        )
    _runtime = WorkerRuntime(
        settings=resolved_settings,
        session_factory=session_factory,
        storage=storage,
        provider_factory=provider_factory,
    )
    return _runtime


def get_worker_runtime() -> WorkerRuntime:
    """Return the active WorkerRuntime, initializing from environment if needed."""
    global _runtime
    if _runtime is None:
        return configure_worker_runtime()
    return _runtime


def reset_worker_runtime() -> None:
    """Clear the cached WorkerRuntime (used in test teardown)."""
    global _runtime
    _runtime = None


def apply_celery_settings(app: Celery, settings: Settings) -> Celery:
    """Apply centralized Settings to a Celery app instance."""
    app.conf.update(
        broker_url=settings.celery_broker_url,
        result_backend=settings.celery_result_backend,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_time_limit=settings.celery_task_time_limit,
        task_soft_time_limit=settings.celery_task_soft_time_limit,
        task_always_eager=settings.celery_task_always_eager,
        task_eager_propagates=False,
        worker_concurrency=settings.celery_worker_concurrency,
        broker_connection_retry_on_startup=True,
        broker_connection_timeout=settings.celery_broker_connection_timeout,
        broker_connection_max_retries=1,
        broker_transport_options={
            "socket_connect_timeout": settings.celery_broker_connection_timeout,
            "socket_timeout": settings.celery_broker_connection_timeout,
        },
        task_publish_retry=False,
        result_expires=86400,
    )
    return app


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Create and configure the LexiLight Celery application."""
    resolved = settings or Settings.from_env()
    configure_logging(
        resolved.log_level,
        secrets_to_mask=(resolved.sarvam_api_key,),
    )
    app = Celery("lexilight", include=["app.worker.tasks"])
    return apply_celery_settings(app, resolved)


celery_app = create_celery_app()
