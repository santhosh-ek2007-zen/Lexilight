"""Top-level API router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import auth, books, chapters, jobs, learning, voice

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(books.router)
api_router.include_router(chapters.router)
api_router.include_router(jobs.router)
api_router.include_router(learning.router)
api_router.include_router(voice.router)
