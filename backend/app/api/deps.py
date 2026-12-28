"""FastAPI dependencies for DB sessions, settings, storage, and authenticated user."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.base import AIProvider
from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.db.session import get_db
from app.models.user import User
from app.services.auth_service import get_user_from_token
from app.storage.local import PrivateLocalStorage

_bearer_scheme = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_storage(request: Request) -> PrivateLocalStorage:
    return request.app.state.storage


def get_session_factory(request: Request) -> sessionmaker[Session]:
    return request.app.state.session_factory


from typing import Any

def get_provider_factory(request: Request) -> Callable[[], AIProvider] | None:
    return getattr(request.app.state, "provider_factory", None)


def get_redis_client_dep(request: Request) -> Any | None:
    return getattr(request.app.state, "redis_client", None)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Missing or invalid Authorization bearer token.")
    return get_user_from_token(db, token=credentials.credentials, settings=settings)
