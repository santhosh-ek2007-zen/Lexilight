"""Initial Phase 2 schema with all 17 LexiLight tables.

Revision ID: 0001_initial_phase2
Revises:
Create Date: 2026-12-27
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_phase2"
down_revision = None
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
UUID_TYPE = sa.Uuid(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("spending_limit_usd", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "books",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("author", sa.String(255), nullable=False, server_default="Unknown"),
        sa.Column("original_filename", sa.String(500), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("total_pages", sa.Integer(), nullable=False),
        sa.Column("empty_pages", JSON_TYPE, nullable=False),
        sa.Column("spending_limit_usd", sa.Float(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="uploaded"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("storage_key", name="uq_books_storage_key"),
    )
    op.create_index("ix_books_user_id", "books", ["user_id"], unique=False)

    op.create_table(
        "chapters",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_index", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("start_page", sa.Integer(), nullable=False),
        sa.Column("end_page", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.String(20), nullable=False, server_default="high"),
        sa.Column("detection_source", sa.String(30), nullable=False, server_default="heading_pattern"),
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(40), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("book_id", "chapter_index", name="uq_chapters_book_index"),
    )
    op.create_index("ix_chapters_book_id", "chapters", ["book_id"], unique=False)

    op.create_table(
        "lessons",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lesson_code", sa.String(100), nullable=False),
        sa.Column("concept", sa.String(500), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("source_pages", JSON_TYPE, nullable=False),
        sa.Column("importance", sa.String(30), nullable=False),
        sa.Column("verification_status", sa.String(30), nullable=False),
        sa.Column("programmatic_evidence", JSON_TYPE, nullable=True),
        sa.Column("semantic_evidence", JSON_TYPE, nullable=True),
        sa.Column("rejection_reasons", JSON_TYPE, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_lessons_book_id", "lessons", ["book_id"], unique=False)
    op.create_index("ix_lessons_chapter_id", "lessons", ["chapter_id"], unique=False)

    op.create_table(
        "story_bibles",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("canon_id", sa.String(100), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("canon_data", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("book_id", name="uq_story_bibles_book_id"),
    )

    op.create_table(
        "story_episodes",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("story_bible_id", UUID_TYPE, sa.ForeignKey("story_bibles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("episode_code", sa.String(100), nullable=False),
        sa.Column("chapter_index", sa.Integer(), nullable=False),
        sa.Column("episode_title", sa.String(500), nullable=False),
        sa.Column("narrative_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("episode_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("human_review_required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("attempts_used", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("verification_history", JSON_TYPE, nullable=False),
        sa.Column("proposed_state_update", JSON_TYPE, nullable=True),
        sa.Column("state_version_after", sa.Integer(), nullable=True),
        sa.Column("fallback_data", JSON_TYPE, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_story_episodes_book_id", "story_episodes", ["book_id"], unique=False)
    op.create_index("ix_story_episodes_chapter_id", "story_episodes", ["chapter_id"], unique=False)

    op.create_table(
        "story_states",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("story_bible_id", UUID_TYPE, sa.ForeignKey("story_bibles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("last_validated_episode_id", UUID_TYPE, sa.ForeignKey("story_episodes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_validated_chapter_index", sa.Integer(), nullable=True),
        sa.Column("state_data", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("story_bible_id", "version", name="uq_story_states_bible_version"),
    )
    op.create_index("ix_story_states_story_bible_id", "story_states", ["story_bible_id"], unique=False)
    op.create_index("ix_story_states_book_id", "story_states", ["book_id"], unique=False)

    op.create_table(
        "story_lesson_links",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("story_episode_id", UUID_TYPE, sa.ForeignKey("story_episodes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lesson_id", UUID_TYPE, sa.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("story_passage", sa.Text(), nullable=False),
        sa.Column("how_lesson_is_taught", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_story_lesson_links_story_episode_id", "story_lesson_links", ["story_episode_id"], unique=False)
    op.create_index("ix_story_lesson_links_lesson_id", "story_lesson_links", ["lesson_id"], unique=False)

    op.create_table(
        "recall_questions",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lesson_id", UUID_TYPE, sa.ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True),
        sa.Column("question_code", sa.String(100), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("expected_answer_points", JSON_TYPE, nullable=False),
        sa.Column("explanation_feedback", sa.Text(), nullable=False),
        sa.Column("difficulty", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_recall_questions_book_id", "recall_questions", ["book_id"], unique=False)
    op.create_index("ix_recall_questions_chapter_id", "recall_questions", ["chapter_id"], unique=False)

    op.create_table(
        "recall_attempts",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recall_question_id", UUID_TYPE, sa.ForeignKey("recall_questions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_answer", sa.Text(), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_recall_attempts_user_id", "recall_attempts", ["user_id"], unique=False)
    op.create_index("ix_recall_attempts_recall_question_id", "recall_attempts", ["recall_question_id"], unique=False)

    op.create_table(
        "case_studies",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("scenario", sa.Text(), nullable=False),
        sa.Column("challenge_question", sa.Text(), nullable=False),
        sa.Column("key_principles_to_apply", JSON_TYPE, nullable=False),
        sa.Column("sample_response_guidance", sa.Text(), nullable=False),
        sa.Column("linked_lesson_codes", JSON_TYPE, nullable=False),
        sa.Column("expected_learning_outcomes", JSON_TYPE, nullable=False),
        sa.Column("explanatory_feedback_guidance", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_case_studies_book_id", "case_studies", ["book_id"], unique=False)
    op.create_index("ix_case_studies_chapter_id", "case_studies", ["chapter_id"], unique=False)

    op.create_table(
        "case_responses",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_study_id", UUID_TYPE, sa.ForeignKey("case_studies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_response", sa.Text(), nullable=False),
        sa.Column("ai_feedback", sa.Text(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_case_responses_user_id", "case_responses", ["user_id"], unique=False)
    op.create_index("ix_case_responses_case_study_id", "case_responses", ["case_study_id"], unique=False)

    op.create_table(
        "review_schedules",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lesson_id", UUID_TYPE, sa.ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True),
        sa.Column("next_review_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("interval_days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("ease_factor", sa.Float(), nullable=False, server_default="2.5"),
        sa.Column("repetitions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(30), nullable=False, server_default="scheduled"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_review_schedules_user_id", "review_schedules", ["user_id"], unique=False)
    op.create_index("ix_review_schedules_book_id", "review_schedules", ["book_id"], unique=False)
    op.create_index("ix_review_schedules_chapter_id", "review_schedules", ["chapter_id"], unique=False)

    op.create_table(
        "review_history",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("review_schedule_id", UUID_TYPE, sa.ForeignKey("review_schedules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_review_history_review_schedule_id", "review_history", ["review_schedule_id"], unique=False)
    op.create_index("ix_review_history_user_id", "review_history", ["user_id"], unique=False)

    op.create_table(
        "reading_progress",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mode", sa.String(30), nullable=False, server_default="story"),
        sa.Column("scroll_position", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("completed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_read_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "chapter_id", name="uq_reading_progress_user_chapter"),
    )
    op.create_index("ix_reading_progress_user_id", "reading_progress", ["user_id"], unique=False)
    op.create_index("ix_reading_progress_book_id", "reading_progress", ["book_id"], unique=False)
    op.create_index("ix_reading_progress_chapter_id", "reading_progress", ["chapter_id"], unique=False)

    op.create_table(
        "processing_jobs",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=True),
        sa.Column("job_type", sa.String(50), nullable=False, server_default="chapter_episode_pipeline"),
        sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
        sa.Column("current_stage", sa.String(100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("result_summary", JSON_TYPE, nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_processing_jobs_user_id", "processing_jobs", ["user_id"], unique=False)
    op.create_index("ix_processing_jobs_book_id", "processing_jobs", ["book_id"], unique=False)
    op.create_index("ix_processing_jobs_chapter_id", "processing_jobs", ["chapter_id"], unique=False)

    op.create_table(
        "ai_usage_logs",
        sa.Column("id", UUID_TYPE, primary_key=True, nullable=False),
        sa.Column("call_id", sa.String(100), nullable=False),
        sa.Column("user_id", UUID_TYPE, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("book_id", UUID_TYPE, sa.ForeignKey("books.id", ondelete="SET NULL"), nullable=True),
        sa.Column("chapter_id", UUID_TYPE, sa.ForeignKey("chapters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("model_version", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(50), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("operation_type", sa.String(100), nullable=False),
        sa.Column("validation_result", sa.String(50), nullable=False, server_default="valid"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.UniqueConstraint("call_id", name="uq_ai_usage_logs_call_id"),
    )
    op.create_index("ix_ai_usage_logs_user_id", "ai_usage_logs", ["user_id"], unique=False)
    op.create_index("ix_ai_usage_logs_book_id", "ai_usage_logs", ["book_id"], unique=False)
    op.create_index("ix_ai_usage_logs_chapter_id", "ai_usage_logs", ["chapter_id"], unique=False)
    op.create_index("ix_ai_usage_logs_timestamp", "ai_usage_logs", ["timestamp"], unique=False)


def downgrade() -> None:
    op.drop_table("ai_usage_logs")
    op.drop_table("processing_jobs")
    op.drop_table("reading_progress")
    op.drop_table("review_history")
    op.drop_table("review_schedules")
    op.drop_table("case_responses")
    op.drop_table("case_studies")
    op.drop_table("recall_attempts")
    op.drop_table("recall_questions")
    op.drop_table("story_lesson_links")
    op.drop_table("story_states")
    op.drop_table("story_episodes")
    op.drop_table("story_bibles")
    op.drop_table("lessons")
    op.drop_table("chapters")
    op.drop_table("books")
    op.drop_table("users")
