"""End-to-end Phase 1 CLI pipeline for LexiLight.

Executes:
PDF -> Chapter extraction -> Boundary confirmation/editing -> Lesson extraction ->
Lesson verification -> Story Bible -> Story generation -> Story verification ->
Recall and case study generation.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# Ensure backend/ is on sys.path when invoked from any working directory.
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.ai.gateway import AIGateway
from app.core.config import Settings
from app.core.exceptions import AIProviderError, AIValidationError, LexiLightError, PipelineError
from app.core.logging import configure_logging, get_logger
from app.pipelines.chapter_detection import (
    ChapterBoundary,
    apply_manual_boundary_edits,
    detect_chapters,
    extract_chapter_content,
)
from app.pipelines.learning_generation import generate_learning_pack
from app.pipelines.lesson_extraction import extract_lessons
from app.pipelines.lesson_verification import verify_lessons
from app.pipelines.pdf_extraction import ExtractedBook, extract_pdf
from app.pipelines.story_bible import (
    StoryBibleManager,
    default_story_canon,
    load_dynamic_state,
    load_story_canon,
)
from app.pipelines.story_verification import generate_and_verify_episode

_LOGGER = get_logger("scripts.process_book")


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "book"


def _parse_page_range(spec: str) -> tuple[int, int]:
    match = re.match(r"^\s*(\d+)\s*[-:]\s*(\d+)\s*$", spec)
    if not match:
        raise ValueError(f"Invalid --pages format {spec!r}. Expected START-END, e.g. 12-24.")
    return int(match.group(1)), int(match.group(2))


def interactive_confirm_chapters(
    book: ExtractedBook,
    boundaries: list[ChapterBoundary],
) -> tuple[list[ChapterBoundary], int]:
    """Interactive CLI confirmation and boundary editing before processing a chapter."""
    current = list(boundaries)

    while True:
        print("\nDetected Chapter Boundaries:")
        print("-" * 72)
        for ch in current:
            status = "confirmed" if ch.confirmed else ch.confidence
            print(
                f"  [{ch.chapter_index}] {ch.title} "
                f"(pages {ch.start_page}-{ch.end_page}, {status})"
            )
        print("-" * 72)
        choice = input(
            "Enter 'y' to confirm, 'e' to edit a boundary, or 'a' to add a chapter: "
        ).strip().lower()

        if choice in ("y", "yes", ""):
            confirmed = apply_manual_boundary_edits(book, current, confirm_all=True)
            break
        if choice == "e":
            idx = int(input("Chapter index to edit: ").strip())
            new_title = input("New title (leave blank to keep current): ").strip()
            new_start = input("New start page (leave blank to keep current): ").strip()
            new_end = input("New end page (leave blank to keep current): ").strip()
            edit: dict[str, Any] = {"action": "update", "chapter_index": idx}
            if new_title:
                edit["title"] = new_title
            if new_start:
                edit["start_page"] = int(new_start)
            if new_end:
                edit["end_page"] = int(new_end)
            current = apply_manual_boundary_edits(book, current, edits=[edit])
        elif choice == "a":
            title = input("Chapter title: ").strip()
            start = int(input("Start page: ").strip())
            end = int(input("End page: ").strip())
            current = apply_manual_boundary_edits(
                book,
                current,
                edits=[{"action": "add", "title": title, "start_page": start, "end_page": end}],
            )
        else:
            print("Invalid option. Choose 'y', 'e', or 'a'.")

    selected_raw = input(
        f"Select chapter index to process (1..{len(confirmed)}, default 1): "
    ).strip()
    selected_idx = int(selected_raw) if selected_raw else 1
    return confirmed, selected_idx


def render_reader_markdown(report: dict[str, Any]) -> str:
    """Render a human-readable Markdown preview for reader testing."""
    ch = report["chapter"]
    lines: list[str] = [
        f"# LexiLight — Chapter {ch['chapter_index']}: {ch['title']}",
        "",
        f"**Book:** {report['book']['title']} (Pages {ch['start_page']}–{ch['end_page']})",
        f"**Episode Status:** `{report['story_outcome']['status']}`",
        "",
    ]

    episode = report["story_outcome"].get("episode")
    if episode:
        lines.extend(
            [
                f"## Story Episode: {episode['episode_title']}",
                "",
                episode["narrative_text"],
                "",
                "### How Lessons Were Woven Into the Story",
                "",
            ]
        )
        for mapping in episode["lesson_mappings"]:
            lines.append(f"- **{mapping['lesson_id']}**: {mapping['how_lesson_is_taught']}")
            lines.append(f"  > \"{mapping['story_passage']}\"")
        lines.append("")
    else:
        fallback = report["story_outcome"]["fallback"]
        lines.extend(
            [
                "## Story Unavailable — Verified Lesson Fallback",
                "",
                f"> {fallback['message']}",
                "",
            ]
        )

    lines.extend(["## Verified Lessons & Source Evidence", ""])
    for lesson in report["lesson_verification"]["verified_lessons"]:
        pages_str = ", ".join(str(p) for p in lesson["source_pages"])
        lines.extend(
            [
                f"### {lesson['lesson_id']}: {lesson['concept']} ({lesson['importance']})",
                f"{lesson['explanation']}",
                f"- **Source Quote (p. {pages_str}):** \"{lesson['source_quote']}\"",
                "",
            ]
        )

    lp = report.get("learning_pack")
    if lp:
        lines.extend(["## Active Recall Questions (3)", ""])
        for q in lp["recall_questions"]:
            lines.extend(
                [
                    f"1. **[{q['difficulty']}]** {q['question']} *(Lesson: {q['lesson_id']})*",
                    f"   - **Key points:** {'; '.join(q['expected_answer_points'])}",
                    f"   - **Feedback:** {q['explanation_feedback']}",
                ]
            )
        cs = lp["case_study"]
        lines.extend(
            [
                "",
                f"## Practical Case Study: {cs['title']}",
                "",
                cs["scenario"],
                "",
                f"**Challenge:** {cs['challenge_question']}",
                "",
                f"**Principles to apply:** {', '.join(cs['key_principles_to_apply'])}",
                "",
                f"**Response guidance:** {cs['sample_response_guidance']}",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "## Learning Pack Unavailable",
                "",
                "> Active recall questions and case study could not be generated for this run.",
                "",
            ]
        )

    telemetry = report["telemetry"]
    lines.extend(
        [
            "## Pipeline Token & Cost Summary",
            "",
            f"- **Total AI Calls:** {telemetry['total_calls']}",
            f"- **Total Tokens:** {telemetry['total_tokens']}",
            f"- **Estimated Cost (USD):** ${telemetry['total_estimated_cost_usd']:.6f}",
            "",
        ]
    )
    return "\n".join(lines)


def run_chapter_pipeline(
    *,
    pdf_path: str | Path,
    gateway: AIGateway,
    settings: Settings,
    chapter_index: int | None = None,
    page_range: tuple[int, int] | None = None,
    manual_edits: list[dict[str, Any]] | None = None,
    auto_confirm: bool = True,
    canon_path: str | Path | None = None,
    state_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    book_id: str | None = None,
    user_id: str = "cli_user",
) -> dict[str, Any]:
    """Execute the complete Phase 1 LexiLight pipeline for one selected chapter."""
    book = extract_pdf(pdf_path)
    resolved_book_id = book_id or _slugify(Path(pdf_path).stem)
    out_root = Path(output_dir) if output_dir else settings.output_dir / resolved_book_id
    out_root.mkdir(parents=True, exist_ok=True)

    detected = detect_chapters(book)

    if page_range is not None:
        start_p, end_p = page_range
        boundaries = apply_manual_boundary_edits(
            book,
            [
                ChapterBoundary(
                    chapter_index=1,
                    title=f"Selected Pages {start_p}-{end_p}",
                    start_page=start_p,
                    end_page=end_p,
                    confidence="high",
                    detection_source="manual",
                    confirmed=True,
                )
            ],
            confirm_all=True,
        )
        chosen_index = 1
    elif manual_edits:
        boundaries = apply_manual_boundary_edits(
            book, detected, edits=manual_edits, confirm_all=True
        )
        chosen_index = chapter_index or 1
    elif not auto_confirm:
        boundaries, interactive_idx = interactive_confirm_chapters(book, detected)
        chosen_index = chapter_index or interactive_idx
    else:
        boundaries = apply_manual_boundary_edits(book, detected, confirm_all=True)
        chosen_index = chapter_index or 1

    boundary_map = {b.chapter_index: b for b in boundaries}
    if chosen_index not in boundary_map:
        raise PipelineError(
            f"Requested chapter {chosen_index} not found. Available: {sorted(boundary_map.keys())}"
        )
    selected_boundary = boundary_map[chosen_index]
    chapter_content = extract_chapter_content(book, selected_boundary)

    extraction = extract_lessons(
        chapter_content, gateway, book_id=resolved_book_id, user_id=user_id
    )
    verification = verify_lessons(
        extraction, chapter_content, gateway, book_id=resolved_book_id, user_id=user_id
    )

    if not verification.verified_lessons:
        raise PipelineError(
            f"Zero lessons passed verification for Chapter {selected_boundary.chapter_index}. "
            "Cannot proceed to story generation without verified lessons."
        )

    canon = load_story_canon(canon_path) if canon_path else default_story_canon(book.title)
    initial_state = load_dynamic_state(state_path) if state_path else None
    bible_manager = StoryBibleManager(canon=canon, initial_state=initial_state)

    story_outcome = generate_and_verify_episode(
        chapter_index=selected_boundary.chapter_index,
        chapter_title=selected_boundary.title,
        verified_lessons=verification.verified_lessons,
        bible_manager=bible_manager,
        gateway=gateway,
        book_id=resolved_book_id,
        user_id=user_id,
    )

    try:
        learning_pack = generate_learning_pack(
            chapter_index=selected_boundary.chapter_index,
            chapter_title=selected_boundary.title,
            verified_lessons=verification.verified_lessons,
            gateway=gateway,
            book_id=resolved_book_id,
            user_id=user_id,
            episode=story_outcome.episode,
        )
    except (AIProviderError, AIValidationError) as exc:
        _LOGGER.warning(
            "Learning pack generation failed for Chapter %d; continuing without learning pack: %s",
            selected_boundary.chapter_index,
            exc,
        )
        learning_pack = None

    bible_manager.save(out_root)

    telemetry_dicts = [t.to_dict() for t in gateway.telemetry_records]
    total_tokens = sum(t["total_tokens"] or 0 for t in telemetry_dicts)
    total_cost = sum(t["estimated_cost_usd"] for t in telemetry_dicts)

    report: dict[str, Any] = {
        "book": {
            "book_id": resolved_book_id,
            "title": book.title,
            "author": book.author,
            "total_pages": book.total_pages,
            "empty_pages": book.empty_pages,
            "source_path": book.source_path,
        },
        "chapter": selected_boundary.model_dump(),
        "lesson_extraction": extraction.model_dump(),
        "lesson_verification": verification.model_dump(),
        "story_outcome": story_outcome.model_dump(),
        "learning_pack": learning_pack.model_dump() if learning_pack is not None else None,
        "telemetry": {
            "total_calls": len(telemetry_dicts),
            "total_tokens": total_tokens,
            "total_estimated_cost_usd": round(total_cost, 6),
            "book_spend_usd": round(gateway.ledger.book_spend_usd.get(resolved_book_id, 0.0), 6),
            "user_spend_usd": round(gateway.ledger.user_spend_usd.get(user_id, 0.0), 6),
            "calls": telemetry_dicts,
        },
    }

    result_json_path = out_root / f"chapter_{selected_boundary.chapter_index:02d}_result.json"
    result_json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    telemetry_path = out_root / f"chapter_{selected_boundary.chapter_index:02d}_telemetry.json"
    telemetry_path.write_text(
        json.dumps(report["telemetry"], indent=2, ensure_ascii=False), encoding="utf-8"
    )

    reader_md_path = out_root / f"chapter_{selected_boundary.chapter_index:02d}_reader_preview.md"
    reader_md_path.write_text(render_reader_markdown(report), encoding="utf-8")

    _LOGGER.info("Saved Phase 1 outputs to %s", out_root)
    return report


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="LexiLight Phase 1 — Transform a self-help book PDF chapter into a verified story episode."
    )
    parser.add_argument("--pdf", required=True, help="Path to the digital PDF book.")
    parser.add_argument("--chapter", type=int, default=None, help="1-indexed chapter number to process.")
    parser.add_argument("--pages", type=str, default=None, help="Manual page range override (e.g. 12-26).")
    parser.add_argument(
        "--auto-confirm",
        action="store_true",
        help="Skip interactive chapter confirmation prompt.",
    )
    parser.add_argument("--canon", type=str, default=None, help="Optional path to custom Story Canon JSON.")
    parser.add_argument("--state", type=str, default=None, help="Optional path to prior Dynamic Story State JSON.")
    parser.add_argument("--output-dir", type=str, default=None, help="Directory for pipeline outputs.")
    parser.add_argument("--book-id", type=str, default=None, help="Book identifier for spending tracking.")
    parser.add_argument("--user-id", type=str, default="cli_user", help="User identifier for spending tracking.")
    parser.add_argument("--env-file", type=str, default=None, help="Optional .env file path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    settings = Settings.from_env(args.env_file)
    configure_logging(settings.log_level, secrets_to_mask=(settings.sarvam_api_key,))

    try:
        gateway = AIGateway(settings=settings)
        page_range = _parse_page_range(args.pages) if args.pages else None
        report = run_chapter_pipeline(
            pdf_path=args.pdf,
            gateway=gateway,
            settings=settings,
            chapter_index=args.chapter,
            page_range=page_range,
            auto_confirm=args.auto_confirm,
            canon_path=args.canon,
            state_path=args.state,
            output_dir=args.output_dir,
            book_id=args.book_id,
            user_id=args.user_id,
        )
    except (LexiLightError, ValueError) as exc:
        print(f"[LexiLight Error] {exc}", file=sys.stderr)
        return 1

    status = report["story_outcome"]["status"]
    ch = report["chapter"]
    lp = report.get("learning_pack")
    recall_count = len(lp["recall_questions"]) if lp is not None else 0
    print(
        f"\nLexiLight Phase 1 complete for Chapter {ch['chapter_index']} ({ch['title']}) "
        f"— status: {status}"
    )
    print(
        f"Verified lessons: {len(report['lesson_verification']['verified_lessons'])}, "
        f"Recall questions: {recall_count}, "
        f"Total tokens: {report['telemetry']['total_tokens']}, "
        f"Est. cost: ${report['telemetry']['total_estimated_cost_usd']:.6f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
