# LexiLight

**LexiLight** transforms self-help and non-fiction books into interconnected story episodes while preserving the author's verified lessons, explaining unfamiliar vocabulary in context, and reinforcing retention through active recall, practical case studies, and spaced repetition.

## Implemented Phases

- **Phase 1 — Core AI Pipeline & Verification:** PDF extraction (`pdfplumber`/`pypdf`), chapter detection & boundary editing, lesson extraction with source quotes & page anchors, programmatic + semantic lesson verification, Story Bible canon & versioned dynamic state, 6-check story verification with non-blocking verified-lesson fallback, and budget-guarded `AIGateway`.
- **Phase 2 — FastAPI Backend & React Reader:** JWT authentication, user ownership enforcement, 17-table PostgreSQL schema with Alembic migrations, private PDF storage, transactional per-user/per-book spend limits (`PersistentAIGateway`), and a React + Vite reader UI.
- **Phase 3 — Durable Workers & Sequential Execution:** Redis + Celery background workers (`process_chapter_task`, `verify_lessons_task`, `recover_stale_jobs_task`), `ProcessingJob` tracking with idempotency keys and retries, optimistic concurrency control on `StoryBible.state_version`, strict `1..N` chapter ordering, immediate verified-lesson availability on chapter open, and optional `AUTO_PREPARE_NEXT_CHAPTER` pre-warming.
- **Phase 4 — Learning Engine:**
  - **Contextual Vocabulary:** Word selection captures word, full paragraph, and word position, requests contextual meaning from Sarvam, and caches in Redis by `(normalized_word, paragraph, word_position, model_version, prompt_version)`.
  - **Active Recall:** 3 questions per chapter (`conceptual`, `application`, `reflection`) evaluated against verified lessons with strengths and missing-points feedback.
  - **Case Studies:** Practical situations per chapter with rich explanatory feedback (`principles_applied`, `missed_principles`, `score`).
  - **Spaced Repetition:** Day 1 → Day 3 → Day 7 → adaptive review scheduling with persisted `ReviewHistory`; each review generates a brand-new practical situation testing the same underlying lesson without repeating the original case study.
  - **Progress Dashboard:** Tracks `chapters_read`, `lessons_studied`, `questions_answered`, `case_studies_completed`, `reviews_due`, and `reviews_completed`, explicitly distinguishing **reading completion** from **demonstrated understanding**.
- **Phase 5 — Voice-Based Teach It Back:** Optional browser audio recording (`MediaRecorder`) with start/stop controls, live timer, permission handling, preview, and 5-minute / 10 MB limits; Sarvam Speech-to-Text integration with language detection and error handling; evaluation grounded in verified source lessons without requiring exact wording; structured feedback (understood, missed, misunderstood, practical understanding, suggestions, recommended revision); and transcript/evaluation history with configurable audio retention and immediate deletion policies.

## Quickstart (Docker Compose — Recommended)

Docker Compose runs PostgreSQL 16, Redis 7, FastAPI backend (with automatic `alembic upgrade head`), Celery worker, and the React + Vite frontend:

```powershell
Copy-Item backend\.env.example backend\.env
# Edit backend\.env and set SARVAM_API_KEY and JWT_SECRET_KEY

docker compose up --build
```

- Frontend: `http://localhost:5173`
- Backend API & Swagger docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`

## Local Development Setup (Without Docker — Windows PowerShell)

Prerequisites:
- Python 3.12+
- Node.js 20+
- PostgreSQL running locally (with a database named `lexilight`)
- Redis running locally (on `localhost:6379`)

### 1. Prepare Database & Environment

Ensure PostgreSQL and Redis are started, and create the `lexilight` database if it does not exist:

```powershell
# Example using psql (adjust user/password if needed)
psql -U postgres -c "CREATE DATABASE lexilight;"
```

Copy `backend/.env.example` to `backend/.env` (skip if `backend/.env` already exists) and set:
- `SARVAM_API_KEY`
- `JWT_SECRET_KEY`
- `DATABASE_URL` (e.g. `postgresql+psycopg://postgres:postgres@localhost:5432/lexilight`)
- `REDIS_URL` (e.g. `redis://localhost:6379/0`)

### 2. Backend API (Terminal 1)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env

.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

### 3. Celery Worker (Terminal 2)

```powershell
cd backend
.\.venv\Scripts\celery.exe -A app.worker.celery_app:celery_app worker --loglevel=info --pool=threads --concurrency=4
```

> Note: `--pool=threads --concurrency=4` is recommended on Windows so I/O-bound AI, DB, and Redis tasks (like fast-path lesson verification and sequential chapter processing) run concurrently instead of blocking one-by-one.

### 4. Frontend (Terminal 3)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser (Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`).

- Frontend: `http://localhost:5173`
- Backend API & Swagger docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/health`

## Phase 1 CLI Runner

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\process_book.py --pdf path\to\book.pdf --chapter 1
```

## Running Tests & Type Checks

```powershell
# Backend test suite (49 tests covering Phases 1–4)
backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# Frontend TypeScript check & production build
cd frontend
npx tsc --noEmit
npm run build
```

## Documentation

- [Phase 1 — Core AI Pipeline & Architecture](docs/phase1_architecture.md)
- [Phase 2 — Backend & Minimal Reader](docs/phase2_backend_and_reader.md)
- [Phase 3 — Async Workers, Sequencing & Resilience](docs/phase3_async_workers_and_sequencing.md)
- [Phase 4 — Learning Engine](docs/phase4_learning_engine.md)
- [Phase 7 — Voice-Based Teach It Back](docs/phase4_voice_teach_back.md)
- [Reader Testing Guide](docs/reader_testing_guide.md)
