"""Phase 2 API tests: auth, ownership, upload/delete, chapter editing, episode & fallback."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.base import Base
from app.main import create_app
from tests.conftest import ScriptedMockProvider, make_json_response
from tests.test_learning_and_pipeline import (
    _learning_payload,
    _lesson_extraction_payload,
    _lesson_semantic_payload,
)
from tests.test_story_generation_and_verification import (
    _episode_payload,
    _semantic_fail,
    _semantic_pass,
)


def _make_phase2_app(tmp_path: Path, provider_factory=None, **setting_overrides):
    db_path = tmp_path / "phase2_test.db"
    settings = Settings(
        sarvam_api_key="test_secret_key_12345",
        database_url=f"sqlite:///{db_path.as_posix()}",
        jwt_secret_key="test-jwt-secret-key-for-phase2-tests",
        private_storage_dir=tmp_path / "private_storage",
        max_upload_size_mb=setting_overrides.pop("max_upload_size_mb", 5),
        output_dir=tmp_path / "outputs",
        celery_task_always_eager=setting_overrides.pop("celery_task_always_eager", True),
        auto_prepare_next_chapter=setting_overrides.pop("auto_prepare_next_chapter", False),
        **setting_overrides,
    )
    app = create_app(settings=settings, provider_factory=provider_factory)
    Base.metadata.create_all(bind=app.state.engine)
    return app, settings


def _register_and_headers(client: TestClient, email: str, name: str = "Reader One") -> tuple[str, dict[str, str]]:
    res = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123!"},
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_auth_register_login_and_current_user(tmp_path: Path) -> None:
    app, _ = _make_phase2_app(tmp_path)
    with TestClient(app) as client:
        # Register
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "alice@example.com",
                "full_name": "Alice Reader",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]

        # Duplicate email rejected
        dup = client.post(
            "/api/auth/register",
            json={
                "email": "ALICE@example.com",
                "full_name": "Alice Two",
                "password": "StrongPassword123!",
            },
        )
        assert dup.status_code == 409

        # Invalid login rejected
        bad_login = client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "WrongPassword!"},
        )
        assert bad_login.status_code == 401

        # Valid login
        login = client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "StrongPassword123!"},
        )
        assert login.status_code == 200
        assert login.json()["user"]["email"] == "alice@example.com"

        # Current user endpoint
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["full_name"] == "Alice Reader"

        # Unauthenticated rejected
        assert client.get("/api/auth/me").status_code == 401


def test_upload_validation_ownership_and_deletion(tmp_path: Path, sample_book_pdf: Path) -> None:
    app, settings = _make_phase2_app(tmp_path, max_upload_size_mb=1)
    with TestClient(app) as client:
        _, alice_headers = _register_and_headers(client, "alice@example.com", "Alice")
        _, bob_headers = _register_and_headers(client, "bob@example.com", "Bob")

        # Reject non-PDF extension
        bad_ext = client.post(
            "/api/books",
            headers=alice_headers,
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        assert bad_ext.status_code == 400

        # Reject fake PDF content
        fake_pdf = client.post(
            "/api/books",
            headers=alice_headers,
            files={"file": ("fake.pdf", b"NOT_A_PDF_HEADER", "application/pdf")},
        )
        assert fake_pdf.status_code == 400

        # Reject oversized PDF (> 1 MB)
        oversized = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 100))
        too_big = client.post(
            "/api/books",
            headers=alice_headers,
            files={"file": ("huge.pdf", oversized, "application/pdf")},
        )
        assert too_big.status_code == 400

        # Valid upload
        with sample_book_pdf.open("rb") as f:
            up = client.post(
                "/api/books",
                headers=alice_headers,
                files={"file": ("atomic.pdf", f, "application/pdf")},
                data={"title": "Atomic Sample"},
            )
        assert up.status_code == 201, up.text
        book = up.json()
        book_id = book["id"]
        assert book["title"] == "Atomic Sample"
        assert book["total_pages"] == 6
        assert len(book["chapters"]) == 2

        # Verify PDF stored privately on disk
        stored_pdfs = list((settings.private_storage_dir / "books").rglob("*.pdf"))
        assert len(stored_pdfs) == 1

        # Ownership enforcement: Bob cannot view, edit, or delete Alice's book
        assert client.get(f"/api/books/{book_id}", headers=bob_headers).status_code == 403
        assert client.get(f"/api/books/{book_id}/chapters", headers=bob_headers).status_code == 403
        assert (
            client.put(
                f"/api/books/{book_id}/chapters/confirm",
                headers=bob_headers,
                json={"edits": [], "confirm_all": True},
            ).status_code
            == 403
        )
        assert client.delete(f"/api/books/{book_id}", headers=bob_headers).status_code == 403

        # Bob's list is empty, Alice's list has 1 book
        assert len(client.get("/api/books", headers=bob_headers).json()["books"]) == 0
        assert len(client.get("/api/books", headers=alice_headers).json()["books"]) == 1

        # Alice deletes book -> private PDF cleaned up
        del_res = client.delete(f"/api/books/{book_id}", headers=alice_headers)
        assert del_res.status_code == 204
        assert list((settings.private_storage_dir / "books").rglob("*.pdf")) == []
        assert client.get(f"/api/books/{book_id}", headers=alice_headers).status_code == 404


def test_chapter_editing_and_validation(tmp_path: Path, sample_book_pdf: Path) -> None:
    app, _ = _make_phase2_app(tmp_path)
    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "editor@example.com", "Editor")
        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("book.pdf", f, "application/pdf")},
            ).json()
        book_id = book["id"]

        # Reject overlapping boundaries
        bad_edit = client.put(
            f"/api/books/{book_id}/chapters/confirm",
            headers=headers,
            json={
                "edits": [{"action": "update", "chapter_index": 1, "start_page": 2, "end_page": 6}],
                "confirm_all": True,
            },
        )
        assert bad_edit.status_code == 400

        # Valid update + confirm
        good_edit = client.put(
            f"/api/books/{book_id}/chapters/confirm",
            headers=headers,
            json={
                "edits": [
                    {
                        "action": "update",
                        "chapter_index": 1,
                        "title": "Chapter 1: Edited Title",
                        "start_page": 2,
                        "end_page": 4,
                    }
                ],
                "confirm_all": True,
            },
        )
        assert good_edit.status_code == 200
        chapters = good_edit.json()
        assert chapters[0]["title"] == "Chapter 1: Edited Title"
        assert chapters[0]["confirmed"] is True
        assert chapters[1]["confirmed"] is True


def test_episode_generation_retrieval_learning_and_progress(
    tmp_path: Path, sample_book_pdf: Path
) -> None:
    def _route_request(request, _idx):
        system_msg = request.system_prompt
        user_msg = request.user_prompt
        if "RecallEvaluation" in system_msg or "EXPECTED ANSWER POINTS:" in user_msg:
            return make_json_response(
                {
                    "is_correct": True,
                    "score": 0.9,
                    "feedback": "Good explanation of daily compounding systems.",
                    "strengths": ["Clear summary"],
                    "missing_points": [],
                }
            )
        if "CASE STUDY:" in user_msg:
            return make_json_response(
                {
                    "score": 0.85,
                    "explanatory_feedback": "Solid application of the two-minute starting rule.",
                    "principles_applied": ["Daily repeatable system"],
                    "missed_principles": [],
                }
            )
        if "lesson_audits" in user_msg:
            return make_json_response(_semantic_pass())
        if "learning_generation" in system_msg or "recall_questions" in user_msg:
            return make_json_response(_learning_payload())
        if "story_bible" in user_msg or "episode_title" in user_msg:
            return make_json_response(_episode_payload(passage_in_text=True))
        if "verifications" in user_msg:
            return make_json_response(_lesson_semantic_payload())
        return make_json_response(_lesson_extraction_payload())

    def provider_factory():
        return ScriptedMockProvider(handler=_route_request)

    app, _ = _make_phase2_app(tmp_path, provider_factory=provider_factory)
    with TestClient(app) as client:
        _, alice_headers = _register_and_headers(client, "reader@example.com", "Alice")
        _, bob_headers = _register_and_headers(client, "other@example.com", "Bob")

        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=alice_headers,
                files={"file": ("atomic.pdf", f, "application/pdf")},
            ).json()
        book_id = book["id"]
        chapter_id = book["chapters"][0]["id"]

        # Unconfirmed chapter blocks generation unless auto_confirm_if_needed=True
        blocked = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/generate",
            headers=alice_headers,
            json={"auto_confirm_if_needed": False},
        )
        assert blocked.status_code == 409

        # Confirm chapters then trigger generation
        client.put(
            f"/api/books/{book_id}/chapters/confirm",
            headers=alice_headers,
            json={"edits": [], "confirm_all": True},
        )
        gen = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/generate",
            headers=alice_headers,
            json={"auto_confirm_if_needed": False},
        )
        assert gen.status_code == 202
        job_id = gen.json()["id"]

        # TestClient runs BackgroundTasks synchronously before returning
        status_res = client.get(f"/api/jobs/{job_id}", headers=alice_headers)
        assert status_res.status_code == 200
        assert status_res.json()["status"] == "completed"

        # Ownership check on job and episode
        assert client.get(f"/api/jobs/{job_id}", headers=bob_headers).status_code == 403
        assert (
            client.get(
                f"/api/books/{book_id}/chapters/{chapter_id}/episode", headers=bob_headers
            ).status_code
            == 403
        )

        # Retrieve validated episode
        ep_res = client.get(
            f"/api/books/{book_id}/chapters/{chapter_id}/episode",
            headers=alice_headers,
        )
        assert ep_res.status_code == 200
        ep = ep_res.json()
        assert ep["status"] == "validated"
        assert ep["state_version_after"] == 1
        assert len(ep["lesson_links"]) == 1

        # Retrieve learning pack and submit answers
        lp_res = client.get(
            f"/api/books/{book_id}/chapters/{chapter_id}/learning",
            headers=alice_headers,
        )
        assert lp_res.status_code == 200
        lp = lp_res.json()
        assert len(lp["recall_questions"]) == 3
        q_id = lp["recall_questions"][0]["id"]
        cs_id = lp["case_study"]["id"]

        att = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/recall/{q_id}/attempt",
            headers=alice_headers,
            json={"user_answer": "Daily systems compound over time."},
        )
        assert att.status_code == 201

        cs_resp = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/case-study/{cs_id}/respond",
            headers=alice_headers,
            json={"user_response": "Start with a 10-minute post-standup habit."},
        )
        assert cs_resp.status_code == 201

        # Save reading progress
        prog = client.put(
            f"/api/books/{book_id}/chapters/{chapter_id}/progress",
            headers=alice_headers,
            json={"mode": "story", "scroll_position": 0.75, "completed": True},
        )
        assert prog.status_code == 200
        assert prog.json()["completed"] is True

        # Combined reader endpoint includes episode, learning pack, and progress
        reader = client.get(
            f"/api/books/{book_id}/chapters/{chapter_id}/reader",
            headers=alice_headers,
        )
        assert reader.status_code == 200
        assert reader.json()["episode"] is not None
        assert reader.json()["reading_progress"]["completed"] is True


def test_verified_lesson_fallback_when_story_validation_fails(
    tmp_path: Path, sample_book_pdf: Path
) -> None:
    def failing_story_provider():
        return ScriptedMockProvider(
            [
                make_json_response(_lesson_extraction_payload()),
                make_json_response(_lesson_semantic_payload()),
                make_json_response(_episode_payload(passage_in_text=False)),
                make_json_response(_semantic_fail()),
                make_json_response(_episode_payload(passage_in_text=False)),
                make_json_response(_semantic_fail()),
                make_json_response(_episode_payload(passage_in_text=False)),
                make_json_response(_semantic_fail()),
                make_json_response(_learning_payload()),
            ]
        )

    app, _ = _make_phase2_app(tmp_path, provider_factory=failing_story_provider)
    with TestClient(app) as client:
        _, headers = _register_and_headers(client, "fallback@example.com", "Fallback User")
        with sample_book_pdf.open("rb") as f:
            book = client.post(
                "/api/books",
                headers=headers,
                files={"file": ("atomic.pdf", f, "application/pdf")},
            ).json()
        book_id = book["id"]
        chapter_id = book["chapters"][0]["id"]

        gen = client.post(
            f"/api/books/{book_id}/chapters/{chapter_id}/generate",
            headers=headers,
            json={"auto_confirm_if_needed": True},
        )
        assert gen.status_code == 202
        job_id = gen.json()["id"]
        job_status = client.get(f"/api/jobs/{job_id}", headers=headers)
        assert job_status.status_code == 200
        assert job_status.json()["status"] == "awaiting_review"

        # Validated episode endpoint returns 404
        assert (
            client.get(
                f"/api/books/{book_id}/chapters/{chapter_id}/episode", headers=headers
            ).status_code
            == 404
        )

        # Verified lesson fallback returns verified lessons and preserved state v0
        fb_res = client.get(
            f"/api/books/{book_id}/chapters/{chapter_id}/fallback",
            headers=headers,
        )
        assert fb_res.status_code == 200
        fb = fb_res.json()
        assert fb["human_review_required"] is True
        assert fb["preserved_state_version"] == 0
        assert len(fb["verified_lessons"]) == 1

        # Reader payload surfaces fallback cleanly
        reader = client.get(
            f"/api/books/{book_id}/chapters/{chapter_id}/reader", headers=headers
        ).json()
        assert reader["episode"] is None
        assert reader["fallback"] is not None
