# LexiLight

**LexiLight** transforms self-help books into engaging, interconnected story episodes while preserving the original author's lessons and reinforcing retention through active recall questions and practical case studies.

## Current Status: Phase 1 — Core AI Pipeline

Phase 1 implements the standalone Python AI pipeline in [backend/](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend):

- **PDF Extraction** ([pdf_extraction.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/pdf_extraction.py)): Page-by-page extraction via `pdfplumber` and `pypdf`, preserving 1-indexed page numbers, paragraph boundaries, empty-page detection, and malformed PDF handling.
- **Chapter Detection & Boundary Editing** ([chapter_detection.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/chapter_detection.py)): Detects chapter headings across varied formats while filtering Table of Contents pages, with interactive CLI confirmation/editing and structured boundary updates.
- **Centralized Sarvam AI Gateway** ([gateway.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/ai/gateway.py), [sarvam.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/ai/providers/sarvam.py)): Environment-based credentials, strict JSON/Pydantic validation, retries, token/cost telemetry, secret redaction in logs, per-book/per-user spending limits, and prompt-injection delimiters (`<untrusted_book_text>` / `<untrusted_story_text>`).
- **Two-Level Lesson Extraction & Verification** ([lesson_extraction.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/lesson_extraction.py), [lesson_verification.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/lesson_verification.py)): Extracts structured lessons, verifies source quotations and page citations programmatically, and audits meaning preservation via AI.
- **Story Bible & Sequential Episode Pipeline** ([story_bible.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/story_bible.py), [story_generation.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/story_generation.py), [story_verification.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/story_verification.py)): Separates immutable Fixed Canon from versioned Dynamic Story State, runs 6 validation checks with up to 2 retries, and falls back safely without mutating state on failure.
- **Learning Pack Generation** ([learning_generation.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/app/pipelines/learning_generation.py)): Produces 3 active recall questions and 1 practical case study per chapter.
- **CLI Runner** ([process_book.py](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/backend/scripts/process_book.py)): Executes the full Phase 1 pipeline for a selected chapter and writes JSON, telemetry, Story Bible snapshots, and a Markdown reader preview.

## Quickstart (Phase 1)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set SARVAM_API_KEY
.\.venv\Scripts\python.exe scripts\process_book.py --pdf path\to\book.pdf --chapter 1
```

## Running Tests

```powershell
cd backend
.\.venv\Scripts\pytest.exe
```

## Additional Documentation

- [Phase 1 Architecture](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/docs/phase1_architecture.md)
- [Reader Testing Guide](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/docs/reader_testing_guide.md)
