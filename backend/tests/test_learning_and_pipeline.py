"""Tests for learning pack generation and end-to-end process_book pipeline."""

from __future__ import annotations

import json
from pathlib import Path

from unittest.mock import patch

from app.core.exceptions import AIProviderError
from app.pipelines.learning_generation import generate_learning_pack
from scripts.process_book import main, run_chapter_pipeline
from tests.conftest import ScriptedMockProvider, make_gateway, make_json_response
from tests.test_story_generation_and_verification import (
    _episode_payload,
    _semantic_fail,
    _semantic_pass,
    _verified_lessons,
)


def _learning_payload() -> dict:
    return {
        "chapter_index": 1,
        "recall_questions": [
            {
                "question_id": "q1",
                "lesson_id": "ch01_l01",
                "question": "Why does the author emphasize daily systems over distant goals?",
                "expected_answer_points": [
                    "Systems drive daily compounding execution",
                    "Goals alone do not sustain routine when motivation dips",
                ],
                "explanation_feedback": "Consistent systems create measurable progress every day.",
                "difficulty": "foundational",
            },
            {
                "question_id": "q2",
                "lesson_id": "ch01_l01",
                "question": "How could you redesign a 2-minute starting ritual for reading each evening?",
                "expected_answer_points": [
                    "Place book on pillow",
                    "Commit to just two minutes to lower starting friction",
                ],
                "explanation_feedback": "Lowering activation energy makes repetition reliable.",
                "difficulty": "applied",
            },
            {
                "question_id": "q3",
                "lesson_id": "ch01_l01",
                "question": "Compare compounding habit returns across 1 week versus 1 year.",
                "expected_answer_points": [
                    "Early differences look invisible",
                    "Long-term divergence becomes decisive",
                ],
                "explanation_feedback": "Delayed payoffs reward patience with steady daily systems.",
                "difficulty": "synthesis",
            },
        ],
        "case_study": {
            "title": "The Overwhelmed Team Lead",
            "scenario": (
                "Priya wants to write technical documentation for her team every quarter, "
                "but keeps postponing until the last week before release when panic sets in "
                "and quality drops."
            ),
            "challenge_question": "How should Priya apply the chapter's system-first principle?",
            "key_principles_to_apply": ["Daily repeatable system", "Two-minute starting rule"],
            "sample_response_guidance": (
                "Priya should replace quarterly goal pressure with a 10-minute post-standup "
                "documentation habit triggered automatically after closing her standup notes."
            ),
            "linked_lesson_ids": ["ch01_l01"],
        },
        "expected_learning_outcomes": [
            "Distinguish systems from goals",
            "Design low-friction daily starting rituals",
        ],
        "explanatory_feedback_guidance": (
            "Evaluate whether responses focus on repeatable daily behaviors rather than willpower."
        ),
    }


def _lesson_extraction_payload() -> dict:
    return {
        "chapter_title": "Chapter 1: Small Habits Compound",
        "lessons": [
            {
                "lesson_id": "ch01_l01",
                "concept": "Systems Over Distant Goals",
                "explanation": "Focusing on repeatable daily systems drives compounding progress better than fixating on distant goals.",
                "source_quote": "Focus on the daily system you repeat rather than obsessing over a distant goal.",
                "source_pages": [2],
                "importance": "core",
            }
        ],
    }


def _lesson_semantic_payload() -> dict:
    return {
        "verifications": [
            {
                "lesson_id": "ch01_l01",
                "supported": True,
                "meaning_preserved": True,
                "approved": True,
                "distortion_notes": "",
                "rationale": "Faithful summary of page 2.",
                "evidence_excerpt": "Focus on the daily system you repeat",
            }
        ]
    }


def test_generate_learning_pack_produces_3_questions_and_case_study(test_settings) -> None:
    provider = ScriptedMockProvider([make_json_response(_learning_payload())])
    gateway = make_gateway(test_settings, provider)

    pack = generate_learning_pack(
        chapter_index=1,
        chapter_title="Small Habits Compound",
        verified_lessons=_verified_lessons(),
        gateway=gateway,
        book_id="b1",
        user_id="u1",
        episode=None,
    )
    assert len(pack.recall_questions) == 3
    assert pack.case_study.title == "The Overwhelmed Team Lead"
    assert pack.case_study.linked_lesson_ids == ["ch01_l01"]


def test_process_book_end_to_end_validated_and_fallback(
    sample_book_pdf: Path, test_settings, tmp_path: Path
) -> None:
    # 1. Successful end-to-end run
    provider_ok = ScriptedMockProvider(
        [
            make_json_response(_lesson_extraction_payload()),
            make_json_response(_lesson_semantic_payload()),
            make_json_response(_episode_payload(passage_in_text=True)),
            make_json_response(_semantic_pass()),
            make_json_response(_learning_payload()),
        ]
    )
    gateway_ok = make_gateway(test_settings, provider_ok)
    out_ok = tmp_path / "out_ok"

    report = run_chapter_pipeline(
        pdf_path=sample_book_pdf,
        gateway=gateway_ok,
        settings=test_settings,
        chapter_index=1,
        auto_confirm=True,
        output_dir=out_ok,
        book_id="atomic_sample",
        user_id="reader_1",
    )

    assert report["story_outcome"]["status"] == "validated"
    assert report["story_outcome"]["updated_state"]["version"] == 1
    assert len(report["lesson_verification"]["verified_lessons"]) == 1
    assert len(report["learning_pack"]["recall_questions"]) == 3
    assert report["telemetry"]["total_calls"] == 5
    assert report["telemetry"]["total_tokens"] > 0

    assert (out_ok / "chapter_01_result.json").exists()
    assert (out_ok / "chapter_01_telemetry.json").exists()
    assert (out_ok / "chapter_01_reader_preview.md").exists()
    assert (out_ok / "story_state_v1.json").exists()

    # 2. Failed-episode fallback run: reader still receives verified lessons & learning pack, state stays v0
    provider_fail = ScriptedMockProvider(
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
    gateway_fail = make_gateway(test_settings, provider_fail)
    out_fail = tmp_path / "out_fail"

    fallback_report = run_chapter_pipeline(
        pdf_path=sample_book_pdf,
        gateway=gateway_fail,
        settings=test_settings,
        chapter_index=1,
        auto_confirm=True,
        output_dir=out_fail,
        book_id="atomic_sample_fail",
        user_id="reader_1",
    )

    assert fallback_report["story_outcome"]["status"] == "needs_human_review"
    assert fallback_report["story_outcome"]["updated_state"]["version"] == 0
    assert fallback_report["story_outcome"]["fallback"] is not None
    assert len(fallback_report["learning_pack"]["recall_questions"]) == 3
    preview_md = (out_fail / "chapter_01_reader_preview.md").read_text(encoding="utf-8")
    assert "Verified Lesson Fallback" in preview_md
    saved_json = json.loads((out_fail / "chapter_01_result.json").read_text(encoding="utf-8"))
    assert saved_json["story_outcome"]["human_review_required"] is True


def test_process_book_handles_failing_learning_pack_gracefully(
    sample_book_pdf: Path, test_settings, tmp_path: Path, capsys
) -> None:
    no_retry_settings = type(test_settings)(
        **{
            **test_settings.__dict__,
            "ai_max_provider_retries": 0,
            "ai_max_json_retries": 0,
        }
    )
    provider = ScriptedMockProvider(
        [
            make_json_response(_lesson_extraction_payload()),
            make_json_response(_lesson_semantic_payload()),
            make_json_response(_episode_payload(passage_in_text=True)),
            make_json_response(_semantic_pass()),
            AIProviderError("Learning generation failed"),
        ]
    )
    gateway = make_gateway(no_retry_settings, provider)
    out_dir = tmp_path / "out_no_learning"

    report = run_chapter_pipeline(
        pdf_path=sample_book_pdf,
        gateway=gateway,
        settings=no_retry_settings,
        chapter_index=1,
        auto_confirm=True,
        output_dir=out_dir,
        book_id="atomic_no_lp",
        user_id="reader_1",
    )

    assert report["story_outcome"]["status"] == "validated"
    assert report["learning_pack"] is None
    assert (out_dir / "chapter_01_result.json").exists()
    assert (out_dir / "chapter_01_telemetry.json").exists()
    preview_md = (out_dir / "chapter_01_reader_preview.md").read_text(encoding="utf-8")
    assert "Learning Pack Unavailable" in preview_md

    # Verify CLI main() also handles learning_pack=None without crashing
    provider_cli = ScriptedMockProvider(
        [
            make_json_response(_lesson_extraction_payload()),
            make_json_response(_lesson_semantic_payload()),
            make_json_response(_episode_payload(passage_in_text=True)),
            make_json_response(_semantic_pass()),
            AIProviderError("Learning generation failed"),
        ]
    )
    out_cli = tmp_path / "out_cli_no_lp"
    with (
        patch("scripts.process_book.Settings.from_env", return_value=no_retry_settings),
        patch("scripts.process_book.AIGateway", return_value=make_gateway(no_retry_settings, provider_cli)),
    ):
        exit_code = main(
            [
                "--pdf",
                str(sample_book_pdf),
                "--chapter",
                "1",
                "--auto-confirm",
                "--output-dir",
                str(out_cli),
            ]
        )
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Recall questions: 0" in captured.out
