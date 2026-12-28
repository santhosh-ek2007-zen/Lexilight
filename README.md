# LexiLight

**LexiLight** transforms self-help books into engaging, interconnected story episodes while preserving the original author's lessons and reinforcing retention through active recall questions and practical case studies.

## Current Status: Phase 2 — Backend & Minimal Reader

Phase 2 integrates the proven Phase 1 AI pipeline into a full-stack web application:

- **FastAPI Backend & Auth** ([backend/app/main.py](backend/app/main.py), [auth.py](backend/app/api/routes/auth.py)): JWT authentication (`/api/auth/register`, `/api/auth/login`, `/api/auth/me`) and strict user ownership enforcement on all books, chapters, jobs, episodes, and progress endpoints.
- **PostgreSQL, SQLAlchemy & Alembic** ([models/](backend/app/models/), [alembic/](backend/alembic/)): 17 relational tables including `users`, `books`, `chapters`, `lessons`, `story_bibles`, `story_states`, `story_episodes`, `story_lesson_links`, `recall_questions`, `recall_attempts`, `case_studies`, `case_responses`, `review_schedules`, `review_history`, `reading_progress`, `processing_jobs`, and `ai_usage_logs`.
- **Persistent AI Usage & Concurrency-Safe Budgets** ([budget_service.py](backend/app/services/budget_service.py)): `PersistentAIGateway` persists every AI call to `ai_usage_logs` and enforces per-user and per-book USD spending limits inside database transactions.
- **Private PDF Storage** ([local.py](backend/app/storage/local.py)): Validates `.pdf` extension, MIME type, file size, `%PDF-` signature, and readable PDF content, with cleanup on failure or deletion.
- **Framework-Agnostic Background Pipeline** ([pipeline_service.py](backend/app/services/pipeline_service.py)): Executes the Phase 1 pipeline via FastAPI `BackgroundTasks` without importing FastAPI (ready for Celery in a future phase; note that `BackgroundTasks` is not durable across server restarts).
- **React + Vite Reader** ([frontend/](frontend/)): Login/register, book library, PDF upload, chapter boundary confirmation & editing, story episode reader with woven lesson links, verified lesson fallback, active recall & case study practice, and reading progress tracking.

## Quickstart (Phase 2 Web App)

### 1. Backend & Database Setup

Create a PostgreSQL database named `lexilight`, then configure `backend/.env`:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env: set SARVAM_API_KEY, DATABASE_URL, and JWT_SECRET_KEY
```

Run migrations and start the FastAPI server:

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

- Health check: `http://127.0.0.1:8000/health`
- API docs: `http://127.0.0.1:8000/docs`

### 2. Frontend Setup (React + Vite)

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser (Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`).

## Phase 1 CLI Runner (Still Supported)

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\process_book.py --pdf path\to\book.pdf --chapter 1
```

## Running Tests & Frontend Build

```powershell
# Backend test suite (Phase 1 + Phase 2)
cd backend
.\.venv\Scripts\pytest.exe

# Frontend typecheck & production build
cd frontend
npm run build
```

## Additional Documentation

- [Phase 1 Architecture](docs/phase1_architecture.md)
- [Reader Testing Guide](docs/reader_testing_guide.md)
