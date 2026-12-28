"""Book routes: upload, list, details, and delete."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_settings, get_storage
from app.core.config import Settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.book import BookDetailResponse, BookListResponse
from app.schemas.job import ProcessingJobResponse
from app.services import book_service, episode_service
from app.storage.local import PrivateLocalStorage

router = APIRouter(prefix="/books", tags=["books"])


@router.post("", response_model=BookDetailResponse, status_code=status.HTTP_201_CREATED)
def upload_book(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: PrivateLocalStorage = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> BookDetailResponse:
    return book_service.upload_book(
        db,
        user=current_user,
        file_stream=file.file,
        filename=file.filename,
        content_type=file.content_type,
        title_override=title,
        storage=storage,
        settings=settings,
    )


@router.get("", response_model=BookListResponse)
def list_books(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BookListResponse:
    return BookListResponse(
        books=book_service.list_books(db, user_id=current_user.id, settings=settings)
    )


@router.get("/{book_id}", response_model=BookDetailResponse)
def get_book_details(
    book_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BookDetailResponse:
    return book_service.get_book_detail(
        db, book_id=book_id, user_id=current_user.id, settings=settings
    )


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_book(
    book_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: PrivateLocalStorage = Depends(get_storage),
) -> None:
    book_service.delete_book(
        db, book_id=book_id, user_id=current_user.id, storage=storage
    )


@router.get("/{book_id}/jobs", response_model=list[ProcessingJobResponse])
def list_book_jobs(
    book_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProcessingJobResponse]:
    return episode_service.list_book_jobs(db, book_id=book_id, user_id=current_user.id)
