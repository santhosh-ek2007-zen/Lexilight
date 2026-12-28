"""FastAPI application factory and exception handlers for LexiLight Phase 2."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.providers.base import AIProvider
from app.api.router import api_router
from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    ChapterDetectionError,
    ConflictError,
    LexiLightError,
    OwnershipError,
    PDFExtractionError,
    ResourceNotFoundError,
    SpendingLimitExceededError,
    StorageValidationError,
)
from app.core.logging import configure_logging
from app.db.session import create_db_engine, create_session_factory
from app.storage.local import PrivateLocalStorage
from app.worker.celery_app import apply_celery_settings, celery_app, configure_worker_runtime


def create_app(
    *,
    settings: Settings | None = None,
    provider_factory: Callable[[], AIProvider] | None = None,
) -> FastAPI:
    """Create and configure the LexiLight FastAPI application."""
    resolved_settings = settings or Settings.from_env()
    configure_logging(
        resolved_settings.log_level,
        secrets_to_mask=(resolved_settings.sarvam_api_key,),
    )

    engine = create_db_engine(resolved_settings.database_url)
    session_factory = create_session_factory(engine)
    storage = PrivateLocalStorage(
        base_dir=resolved_settings.private_storage_dir,
        max_upload_bytes=resolved_settings.max_upload_bytes,
    )

    apply_celery_settings(celery_app, resolved_settings)
    configure_worker_runtime(
        settings=resolved_settings,
        session_factory=session_factory,
        storage=storage,
        provider_factory=provider_factory,
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        yield
        engine.dispose()

    app = FastAPI(
        title="LexiLight API",
        version="2.0.0",
        description="Phase 2 Backend & Minimal Reader API for LexiLight",
        lifespan=lifespan,
    )

    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.storage = storage
    app.state.provider_factory = provider_factory

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AuthenticationError)
    async def _auth_error(_: Request, exc: AuthenticationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": str(exc)},
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.exception_handler(OwnershipError)
    async def _ownership_error(_: Request, exc: OwnershipError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": str(exc)},
        )

    @app.exception_handler(ResourceNotFoundError)
    async def _not_found_error(_: Request, exc: ResourceNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": str(exc)},
        )

    @app.exception_handler(ConflictError)
    async def _conflict_error(_: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": str(exc)},
        )

    @app.exception_handler(SpendingLimitExceededError)
    async def _budget_error(_: Request, exc: SpendingLimitExceededError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            content={"detail": str(exc)},
        )

    async def _validation_error(_: Request, exc: LexiLightError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": str(exc)},
        )

    app.add_exception_handler(StorageValidationError, _validation_error)
    app.add_exception_handler(PDFExtractionError, _validation_error)
    app.add_exception_handler(ChapterDetectionError, _validation_error)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api_router)
    return app


app = create_app()
