# LexiLight — Phase 1 Architecture

## Module Layout

```text
backend/
  app/
    ai/
      gateway.py              # Centralized AI gateway, retries, telemetry, spending limits
      providers/
        base.py               # Abstract AIProvider contract
        sarvam.py             # Sarvam AI HTTP client (api-subscription-key, timeouts, redaction)
      prompts/
        templates.py          # Versioned prompts with untrusted-input XML boundaries
      schemas/
        lessons.py            # ExtractedLesson, VerifiedLesson, LessonVerificationResult
        story.py              # StoryCanon, DynamicStoryState, StoryEpisode, EpisodeGenerationOutcome
        learning.py           # RecallQuestion, CaseStudy, LearningPack
      validators/
        json_validator.py     # Strict JSON extraction & Pydantic schema validation
    pipelines/
      pdf_extraction.py       # pdfplumber + pypdf page-by-page extraction
      chapter_detection.py    # Chapter detection, TOC filtering, manual boundary edits
      lesson_extraction.py    # Structured lesson extraction from confirmed chapter
      lesson_verification.py  # Level A programmatic + Level B AI semantic verification
      story_bible.py          # Fixed canon & versioned dynamic state manager
      story_generation.py     # Sequential story episode generation
      story_verification.py   # 6-check validation, up to 2 retries, non-blocking fallback
      learning_generation.py  # 3 recall questions + 1 case study generation
    core/
      config.py               # Environment-loaded Settings
      exceptions.py           # Typed domain exceptions
      logging.py              # Structured JSON logging with secret redaction
  scripts/
    process_book.py           # End-to-end CLI pipeline runner
  tests/                      # Pytest suite with mocked AI provider & ReportLab PDFs
```

## Pipeline Data Flow

1. `extract_pdf(pdf_path)` parses every page with `pdfplumber` (falling back to `pypdf` per page), detects empty pages, preserves paragraph breaks, and returns `ExtractedBook`.
2. `detect_chapters(book)` scans non-TOC pages for chapter headings, falls back gracefully to a single full-book chapter when headings are absent, and accepts manual boundary confirmation/editing via `apply_manual_boundary_edits` or interactive CLI prompts.
3. `extract_lessons(...)` calls `AIGateway` to produce candidate lessons with quotes and 1-indexed `source_pages`.
4. `verify_lessons(...)` executes:
   - **Programmatic check:** Confirms cited pages exist in the chapter and normalized `source_quote` appears on those cited pages.
   - **Semantic check:** Confirms the cited passage genuinely supports the lesson without distorting author meaning.
5. `generate_and_verify_episode(...)` uses only `verified_lessons`, the immutable `StoryCanon`, and the latest validated `DynamicStoryState`:
   - Runs 6 validation checks: `structured_output`, `lesson_coverage`, `quote_verification`, `non_verbatim_adaptation`, `lesson_preservation`, and `continuity`.
   - Allows 1 initial attempt + up to 2 retries with targeted remediation feedback.
   - Advances `DynamicStoryState` version **only** when validation passes; otherwise flags `needs_human_review`, preserves the prior state version, and emits a `FailedEpisodeFallback` containing verified lessons and page references.
6. `generate_learning_pack(...)` creates 3 active recall questions and 1 practical case study anchored to the verified lessons.

## Security & Reliability Controls

- **Prompt Injection Isolation:** All extracted PDF text and generated draft text is wrapped in `<untrusted_book_text>` / `<untrusted_story_text>` tags with explicit system-level boundaries prohibiting instruction overrides or secret disclosure.
- **Secret Protection:** `SARVAM_API_KEY` is loaded from environment variables, marked `repr=False` on `Settings`, and automatically scrubbed by `SecretRedactingFilter` and error sanitizers.
- **Spending Controls:** `SpendingLedger` enforces both `BOOK_SPENDING_LIMIT_USD` and `USER_SPENDING_LIMIT_USD` across all AI gateway invocations.
