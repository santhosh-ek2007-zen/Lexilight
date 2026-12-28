# LexiLight — Phase 3: Async Workers, Sequencing & Resilience

Phase 3 replaces ephemeral in-process background tasks with durable **Celery + Redis** workers, strict sequential chapter ordering (`1..N`), optimistic concurrency control on story state, and immediate lesson availability when opening chapters.

## Worker & Broker Architecture

- **Celery App:** [celery_app.py](../backend/app/worker/celery_app.py) configures Redis as broker (`CELERY_BROKER_URL`) and result backend (`CELERY_RESULT_BACKEND`), `acks_late=True`, `worker_prefetch_multiplier=1`, and configurable time limits (`CELERY_TASK_TIME_LIMIT`, `CELERY_TASK_SOFT_TIME_LIMIT`).
- **Tasks:** [tasks.py](../backend/app/worker/tasks.py) defines:
  - `process_chapter_task(job_id)` — runs lesson extraction/verification (if needed), sequential story generation/verification, and learning pack generation, with automatic exponential-backoff retries on transient `AIProviderError`s.
  - `verify_lessons_task(job_id, chapter_id)` — fast-path task to extract and verify lessons immediately when a user opens a chapter.
  - `recover_stale_jobs_task()` — marks jobs stuck in `processing` past `CELERY_JOB_STALE_TIMEOUT_SECONDS` as `failed` so chapters do not remain permanently locked.

## Database Additions (Migration `0002_phase3_celery`)

Migration: [0002_phase3_celery_jobs_and_sequencing.py](../backend/alembic/versions/0002_phase3_celery_jobs_and_sequencing.py)

- `processing_jobs`: added `celery_task_id`, `idempotency_key` (unique), `retry_count`, `max_retries`, and `pending` default status.
- `story_bibles`: added `state_version` integer column for optimistic concurrency control (OCC).

## Sequential Chapter Ordering & Optimistic Concurrency

Because each story episode depends on the canon and dynamic state produced by all preceding chapters (`1..N-1`), [sequencing_service.py](../backend/app/services/sequencing_service.py) enforces strict in-order execution:

1. **Opening Chapter N (`POST /api/books/{book_id}/chapters/{chapter_id}/open`):**
   - Immediately returns any already-verified lessons and reader state (`ChapterOpenResponse`).
   - If Chapter N lacks verified lessons, queues `verify_lessons_task` so lessons appear in the reader without waiting for preceding story episodes.
   - Plans missing chapters `1..N` in ascending `chapter_index` order (`plan_chapter_sequence`), creating `ProcessingJob` rows with idempotency support (`Idempotency-Key` header or `idempotency_key` field).
2. **Chain Advancement:**
   - When Chapter `k` finishes `process_chapter_task`, it automatically dispatches the next pending job for Chapter `k + 1` up to `N`.
   - When `AUTO_PREPARE_NEXT_CHAPTER=true`, completing Chapter `N` also pre-schedules Chapter `N + 1` if confirmed.
3. **Optimistic Concurrency Control:**
   - `StoryBible.state_version` is checked and incremented atomically (`UPDATE ... WHERE state_version = expected_version`) when persisting a validated episode's updated `StoryState`. If a concurrent update occurs, `ConflictError` is raised rather than corrupting continuity.

## Phase 3 API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/books/{book_id}/chapters/{chapter_id}/generate` | Queue chapter episode generation (and missing preceding chapters) |
| `POST` | `/api/books/{book_id}/chapters/{chapter_id}/open` | Open chapter N: return available lessons immediately and schedule `1..N` |
| `GET` | `/api/books/{book_id}/chapters/{chapter_id}/status` | Poll latest `ProcessingJob` status and `current_stage` |
| `GET` | `/api/books/{book_id}/jobs` | List all `ProcessingJob` records for a book |
| `GET` | `/api/jobs/{job_id}` | Get status of a specific `ProcessingJob` |

## Verification

- Tests in [test_phase3_celery_and_sequencing.py](../backend/tests/test_phase3_celery_and_sequencing.py) verify idempotent job creation, sequential `1..N` planning and execution, immediate verified-lesson availability on `open`, OCC version conflict detection, retry/timeout handling, and `AUTO_PREPARE_NEXT_CHAPTER`.
