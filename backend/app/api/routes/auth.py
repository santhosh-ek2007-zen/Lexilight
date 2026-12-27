"""Authentication routes: register, login, and current user."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_settings
from app.core.config import Settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from app.services.auth_service import authenticate_user, register_user
from app.services.budget_service import get_effective_user_limit, get_user_spend_usd

router = APIRouter(prefix="/auth", tags=["auth"])


def _user_to_response(db: Session, user: User, settings: Settings) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        spending_limit_usd=get_effective_user_limit(db, user.id, settings),
        current_spend_usd=round(get_user_spend_usd(db, user.id), 6),
        created_at=user.created_at,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    user, token = register_user(
        db,
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        settings=settings,
    )
    return TokenResponse(
        access_token=token,
        user=_user_to_response(db, user, settings),
    )


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    user, token = authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
        settings=settings,
    )
    return TokenResponse(
        access_token=token,
        user=_user_to_response(db, user, settings),
    )


@router.get("/me", response_model=UserResponse)
def me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    return _user_to_response(db, current_user, settings)
