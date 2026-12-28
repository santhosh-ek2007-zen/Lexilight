# LexiLight — Phase 2: Backend & Minimal Reader

Phase 2 integrates the Phase 1 AI pipeline into a multi-user web application backed by FastAPI, PostgreSQL, SQLAlchemy 2.0, Alembic, and a React + Vite reader.

## Architecture Overview

```text
frontend/src/
  api/client.ts               # Typed API client with JWT bearer auth
  components/
    AuthView.tsx              # Register & login UI
    BookLibrary.tsx           # Book list, PDF upload, delete
    ChapterEditor.tsx         # Chapter boundary review, edit, confirm
    ReaderView.tsx            # Story episode, verified lessons, recall, case study, progress
  types/api.ts                # TypeScript interfaces matching FastAPI schemas

backend/app/
  api/
    deps.py                   # DB session, settings, storage, current_user dependencies
    router.py                 # Top-level /api router
    routes/
      auth.py                 # /api/auth/*
      books.py                # /api/books/*
      chapters.py             # /api/books/{book_id}/chapters/*
  core/
    security.py               # Password hashing (bcrypt) & JWT HS256 tokens
  db/
    base.py                   # Declarative Base, portable UUIDType & JSONType
    session.py                # SQLAlchemy engine & sessionmaker
  models/                     # 17 relational ORM tables
  schemas/                    # Pydantic request/response contracts
  services/
    auth_service.py           # User registration, login, token verification
    book_service.py           # PDF upload validation, ownership, deletion
    budget_service.py         # PersistentAIGateway & transactional spend limits
    chapter_service.py        # Chapter listing & boundary confirmation/edits
    episode_service.py        # Episode, fallback, learning pack, combined reader payloads
    progress_service.py       # Reading progress persistence
  storage/
    local.py                  # PrivateLocalStorage for uploaded PDFs
```

## Database Schema (17 Tables)

Initial migration: [0001_initial_phase2_schema.py](../backend/alembic/versions/0001_initial_phase2_schema.py)

- **Identity & Usage:** `users`, `ai_usage_logs`
- **Books & Lessons:** `books`, `chapters`, `lessons`
- **Story Continuity:** `story_bibles`, `story_states`, `story_episodes`, `story_lesson_links`
- **Learning & Spaced Repetition:** `recall_questions`, `recall_attempts`, `case_studies`, `case_responses`, `review_schedules`, `review_history`
- **Progress & Jobs:** `reading_progress`, `processing_jobs`

## Security & Budget Controls

- **Authentication & Ownership:** All endpoints under `/api/books`, `/api/jobs`, `/api/reviews`, and `/api/progress` require a valid JWT bearer token (`Authorization: Bearer <token>`) and enforce `book.user_id == current_user.id` (returning `403 Forbidden` on cross-user access).
- **Private PDF Storage:** `PrivateLocalStorage` validates `.pdf` extension, MIME type, max file size (`MAX_UPLOAD_SIZE_MB`), `%PDF-` magic header, and readable PDF pages before persisting; files are stored outside static web roots and cleaned up on failure or book deletion.
- **Transactional Spending Limits:** `PersistentAIGateway` in [budget_service.py](../backend/app/services/budget_service.py) persists every AI call to `ai_usage_logs` and atomically enforces per-book (`BOOK_SPENDING_LIMIT_USD`) and per-user (`USER_SPENDING_LIMIT_USD`) limits.

## Phase 2 API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/auth/register` | Create user account and return JWT |
| `POST` | `/api/auth/login` | Authenticate user and return JWT |
| `GET` | `/api/auth/me` | Return authenticated user profile & spend |
| `GET` | `/api/books` | List books owned by current user |
| `POST` | `/api/books` | Upload PDF, extract pages, detect candidate chapters |
| `GET` | `/api/books/{book_id}` | Get book detail, chapters, and story bible summary |
| `DELETE` | `/api/books/{book_id}` | Delete book, DB records, and stored PDF |
| `GET` | `/api/books/{book_id}/chapters` | List chapters for a book |
| `PUT` | `/api/books/{book_id}/chapters/confirm` | Confirm or edit chapter boundaries |
| `GET` | `/api/books/{book_id}/chapters/{chapter_id}/episode` | Get validated story episode |
| `GET` | `/api/books/{book_id}/chapters/{chapter_id}/fallback` | Get verified lesson fallback when episode needs review |
| `GET` | `/api/books/{book_id}/chapters/{chapter_id}/learning` | Get 3 active recall questions + 1 case study |
| `GET` | `/api/books/{book_id}/chapters/{chapter_id}/reader` | Combined reader payload (episode/fallback + lessons + learning + progress) |
| `PUT` | `/api/books/{book_id}/chapters/{chapter_id}/progress` | Save reading mode, scroll position, and completion |

## Verification

- Tests in [test_phase2_api.py](../backend/tests/test_phase2_api.py) and [test_phase2_budget.py](../backend/tests/test_phase2_budget.py) cover auth, ownership isolation, upload validation, chapter editing, episode/fallback serving, and concurrent budget enforcement.
