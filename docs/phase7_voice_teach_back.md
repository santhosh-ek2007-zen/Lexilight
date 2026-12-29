# Phase 7 — Voice-Based Teach It Back

Phase 7 adds optional voice-based active learning on top of LexiLight's existing verified-lesson and practice workflows. Users can verbally explain a chapter in their own words, get it transcribed by Sarvam Speech-to-Text, and receive structured feedback grounded in the chapter's verified source lessons.

## Features

- **Browser Audio Recording (`frontend/src/components/VoiceTeachBack.tsx`):**
  - Uses `MediaRecorder` with Start / Stop controls and a live recording timer.
  - Handles microphone permission errors with clear guidance.
  - Enforces a **5-minute duration limit** (auto-stops at 5:00) and a **10 MB upload limit**.
  - Provides an in-browser `<audio>` preview with Record Again and Discard actions before uploading.
  - Uploads securely via authenticated `multipart/form-data` using the user's JWT bearer token.
- **Sarvam Speech-to-Text (`backend/app/services/stt_service.py`):**
  - Validates supported formats (`webm`, `wav`, `mp3`, `ogg`, `mp4`, `m4a`, `flac`, `aac`), file size, and duration.
  - Sends audio to Sarvam STT using `api-subscription-key` authentication.
  - Captures `transcript` and `language_code` (where available).
  - Handles timeouts, HTTP `415`/4xx/5xx responses, unsupported formats, and empty transcripts.
- **Verified-Lesson Evaluation (`backend/app/services/voice_service.py`):**
  - Compares the spoken transcript against the chapter's verified lessons (`concept`, `importance`, `explanation`, `source_quote`) via `PersistentAIGateway`.
  - Explicitly does **not** require exact reproduction of the author's wording.
  - Evaluates and returns:
    - `score` (0.0–1.0) and `overall_summary`
    - `correctly_explained` (what you understood)
    - `missing_concepts` (what was missed)
    - `misunderstandings` and `incorrect_interpretations` (what was misunderstood)
    - `practical_understanding`
    - `suggestions_for_improvement`
    - `recommended_revision`
- **History & Privacy:**
  - Stores transcripts and evaluation history in `voice_teach_back_attempts` (Alembic migration `0005_phase7_voice_teach_back`).
  - Defaults to `VOICE_AUDIO_RETENTION_HOURS=0` (deletes uploaded audio immediately after transcription).
  - Supports deleting retained audio (`DELETE .../audio`) while keeping transcript/evaluation history, or deleting an entire attempt (`DELETE .../{attempt_id}`).

## Configuration

Optional environment variables in `backend/.env`:

| Variable | Default | Description |
|---|---|---|
| `SARVAM_STT_URL` | `https://api.sarvam.ai/speech-to-text` | Sarvam STT endpoint |
| `SARVAM_STT_MODEL` | `saarika:v2.5` | Sarvam STT model |
| `VOICE_MAX_UPLOAD_SIZE_MB` | `10` | Maximum audio upload size |
| `VOICE_MAX_DURATION_SECONDS` | `300` | Maximum recording duration (5 min) |
| `VOICE_AUDIO_RETENTION_HOURS` | `0` | Hours to retain audio (`0` = delete immediately) |

## API Endpoints

All endpoints require JWT authentication and chapter ownership:

- `POST /api/books/{book_id}/chapters/{chapter_id}/voice-teach-back`
- `GET /api/books/{book_id}/chapters/{chapter_id}/voice-teach-back/history`
- `DELETE /api/books/{book_id}/chapters/{chapter_id}/voice-teach-back/{attempt_id}/audio`
- `DELETE /api/books/{book_id}/chapters/{chapter_id}/voice-teach-back/{attempt_id}`

## Running Tests

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests\test_voice_teach_back.py -v
```
