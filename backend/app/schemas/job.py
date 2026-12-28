"""Processing job status API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class ProcessingJobResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    book_id: uuid.UUID
    chapter_id: uuid.UUID | None = None
    celery_task_id: str | None = None
    idempotency_key: str | None = None
    job_type: str
    status: str
    current_stage: str | None = None
    retry_count: int = 0
    max_retries: int = 3
    error_message: str | None = None
    result_summary: dict | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
