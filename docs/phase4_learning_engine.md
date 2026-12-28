# LexiLight — Phase 4: Learning Engine

Phase 4 turns LexiLight from a story reader into a complete active learning system covering contextual vocabulary, lesson-grounded active recall evaluation, explanatory case study feedback, spaced repetition with non-repeating scenarios, and mastery progress tracking.

## 1. Contextual Vocabulary (Sarvam + Redis)

- **Service:** [vocabulary_service.py](../backend/app/services/vocabulary_service.py)
- **Endpoint:** `POST /api/books/{book_id}/chapters/{chapter_id}/vocabulary`
- When a reader selects a word in [ReaderView.tsx](file:///c:/Users/SANTOSH/OneDrive/Desktop/Lexilight/frontend/src/components/ReaderView.tsx), the client sends:
  - `word`
  - `paragraph` (full paragraph context)
  - `word_position` (0-based word index in the paragraph)
- Sarvam returns a `ContextualVocabularyMeaning` (`part_of_speech`, `concise_definition`, `contextual_explanation`).
- **Redis Cache Identity:** `build_vocab_cache_key` computes a SHA-256 digest over all five required dimensions:
  1. `normalized_word` (trimmed, edge-punctuation stripped, lowercased)
  2. `paragraph` (full paragraph text)
  3. `word_position`
  4. `model_version` (`settings.sarvam_model`)
  5. `prompt_version` (`contextual_vocab.v1`)

## 2. Active Recall (3 Question Types + Verified Lesson Evaluation)

- **Generation:** [learning_generation.py](../backend/app/pipelines/learning_generation.py) generates 3 questions per chapter:
  1. **Conceptual understanding** (`difficulty="foundational"`, `question_type="conceptual"`)
  2. **Application** (`difficulty="applied"`, `question_type="application"`)
  3. **Reflection or decision-making** (`difficulty="synthesis"`, `question_type="reflection"`)
- **Evaluation:** `POST /api/books/{book_id}/chapters/{chapter_id}/recall/{question_id}/attempt` calls `evaluate_and_record_recall_attempt` in [learning_engine_service.py](../backend/app/services/learning_engine_service.py).
  - Evaluates the reader's answer against the chapter's **verified lessons** and `expected_answer_points`.
  - Persists `is_correct`, `score` (`0.0–1.0`), `feedback`, `strengths`, and `missing_points` on `RecallAttempt`.

## 3. Case Studies (Explanatory Feedback)

- **Evaluation:** `POST /api/books/{book_id}/chapters/{chapter_id}/case-study/{case_study_id}/respond` calls `evaluate_and_record_case_response`.
  - Evaluates the reader's decision against the case study's `key_principles_to_apply`, `sample_response_guidance`, and verified lessons.
  - Returns and persists rich explanatory feedback (`ai_feedback`, `score`, `principles_applied`, `missed_principles`) rather than only a numeric mark.

## 4. Spaced Repetition (Day 1 → Day 3 → Day 7)

- **Migration:** [0003_phase4_learning_engine.py](../backend/alembic/versions/0003_phase4_learning_engine.py) adds `question_type`, `evaluation_details`, `pending_situation`, and rich `review_history` fields.
- **Schedule Progression:**
  - Initial schedule is created for **Day 1** (`interval_days=1`, `repetitions=0`) when a user completes reading a chapter, answers a recall question, submits a case study, or calls `POST /api/books/{book_id}/chapters/{chapter_id}/reviews/schedule`.
  - Successful reviews (`rating >= 3`) advance **Day 1 → Day 3 → Day 7 → adaptive** (`max(14, round(interval_days * ease_factor))`).
  - Low ratings (`rating <= 2`) reset the interval back to **Day 1** so struggling lessons are revisited promptly.
- **Non-Repeating Practical Situations:**
  - `GET /api/reviews/{schedule_id}/situation` generates a brand-new practical situation testing the same underlying verified lesson(s), explicitly passing the original `CaseStudy` and all prior `ReviewHistory` scenarios as disallowed repetitions and rejecting verbatim duplicates.
  - `POST /api/reviews/{schedule_id}/submit` evaluates the response, persists a `ReviewHistory` entry, and advances the `ReviewSchedule`.

## 5. Progress Tracking

- **Endpoint:** `GET /api/progress` (optional `?book_id=...`)
- **Service:** `get_learning_progress` in [progress_service.py](../backend/app/services/progress_service.py)
- Tracks `chapters_read`, `lessons_studied`, `questions_answered`, `case_studies_completed`, `reviews_due`, and `reviews_completed`.
- **Separates Reading Completion from Demonstrated Understanding:**
  - `reading_completion` reflects linear chapter completion (`chapters_read / total_chapters`).
  - `demonstrated_understanding` reflects active recall accuracy, case study completion, and spaced-repetition reviews (`understanding_rate`), ensuring passive reading alone never inflates demonstrated understanding.
- Surfaced in [LearningDashboard.tsx](../frontend/src/components/LearningDashboard.tsx) via the **Progress & Reviews** view.

## Verification

- Tests in [test_phase4_learning_engine.py](../backend/tests/test_phase4_learning_engine.py) verify:
  - All 5 contextual vocabulary Redis cache identity dimensions and cache hit/miss behavior.
  - 3-type question generation (`conceptual`, `application`, `reflection`).
  - Lesson-grounded recall evaluation and explanatory case study feedback.
  - Day 1 → Day 3 → Day 7 spaced repetition scheduling, low-rating reset, non-repeating new review situations, and persisted `ReviewHistory`.
  - Separation of reading completion from demonstrated understanding in `/api/progress`.
