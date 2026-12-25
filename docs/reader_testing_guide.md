# LexiLight Phase 1 — Reader Testing Guide

Before moving to Phase 2, test the Phase 1 pipeline with a real digital self-help PDF chapter and have 2–3 readers review the generated preview.

## 1. Run on a Real PDF Chapter

1. Configure `backend/.env` from `backend/.env.example` with a valid `SARVAM_API_KEY`.
2. Run the interactive CLI from `backend/`:

```powershell
.\.venv\Scripts\python.exe scripts\process_book.py --pdf "C:\path\to\self_help_book.pdf"
```

3. Review the detected chapters table, edit boundaries if needed (`e`), confirm (`y`), and choose the chapter index to process.
   - To bypass detection and test a specific page range directly:
     ```powershell
     .\.venv\Scripts\python.exe scripts\process_book.py --pdf "C:\path\to\self_help_book.pdf" --pages 15-32 --auto-confirm
     ```

## 2. Inspect Generated Outputs

Outputs are written to `backend/outputs/<book_slug>/`:

- `chapter_01_reader_preview.md` — Clean Markdown document for human readers (story episode, lesson-to-story mappings, verified lessons with source quotes/pages, 3 recall questions, 1 practical case study).
- `chapter_01_result.json` — Complete structured pipeline output including verification details.
- `chapter_01_telemetry.json` — Token counts, latencies, retries, and estimated USD cost per AI call.
- `story_canon.json` and `story_state_v*.json` — Story Bible canon and versioned dynamic state snapshots.

## 3. Reader Evaluation Checklist

Ask readers to evaluate `chapter_01_reader_preview.md` on:

1. **Lesson Fidelity:** Do the verified lessons accurately reflect the chapter without distortion?
2. **Narrative Engagement:** Does the story feel natural and compelling rather than preachy or textbook-like?
3. **Passage Grounding:** Does each mapped story passage clearly demonstrate its linked lesson?
4. **Recall & Case Study Quality:** Are the 3 recall questions thought-provoking, and does the case study feel realistic and actionable?
5. **Fallback Gracefulness (if triggered):** If an episode failed validation, did the verified lesson fallback still provide clear value?
