"""Add voice_teach_back_attempts table for Phase 7 voice-based teach-it-back.

Revision ID: 0005_phase7_voice_teach_back
Revises: 0004_repair_story_versions
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.db.base import JSONType, UUIDType

revision: str = "0005_phase7_voice_teach_back"
down_revision: str | None = "0004_repair_story_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "voice_teach_back_attempts",
        sa.Column("id", UUIDType, nullable=False),
        sa.Column("user_id", UUIDType, nullable=False),
        sa.Column("book_id", UUIDType, nullable=False),
        sa.Column("chapter_id", UUIDType, nullable=False),
        sa.Column("transcript", sa.Text(), nullable=False),
        sa.Column("detected_language", sa.String(length=32), nullable=True),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("audio_filename", sa.String(length=255), nullable=True),
        sa.Column("audio_mime_type", sa.String(length=100), nullable=True),
        sa.Column("audio_size_bytes", sa.Integer(), nullable=True),
        sa.Column("audio_storage_path", sa.String(length=500), nullable=True),
        sa.Column("audio_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audio_retention_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("overall_summary", sa.Text(), nullable=True),
        sa.Column("correctly_explained", JSONType, nullable=False),
        sa.Column("missing_concepts", JSONType, nullable=False),
        sa.Column("misunderstandings", JSONType, nullable=False),
        sa.Column("incorrect_interpretations", JSONType, nullable=False),
        sa.Column("practical_understanding", sa.Text(), nullable=True),
        sa.Column("suggestions_for_improvement", JSONType, nullable=False),
        sa.Column("recommended_revision", JSONType, nullable=False),
        sa.Column("evaluation_details", JSONType, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["book_id"], ["books.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["chapter_id"], ["chapters.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_voice_teach_back_attempts_book_id"),
        "voice_teach_back_attempts",
        ["book_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_voice_teach_back_attempts_chapter_id"),
        "voice_teach_back_attempts",
        ["chapter_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_voice_teach_back_attempts_user_id"),
        "voice_teach_back_attempts",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_voice_teach_back_attempts_user_id"),
        table_name="voice_teach_back_attempts",
    )
    op.drop_index(
        op.f("ix_voice_teach_back_attempts_chapter_id"),
        table_name="voice_teach_back_attempts",
    )
    op.drop_index(
        op.f("ix_voice_teach_back_attempts_book_id"),
        table_name="voice_teach_back_attempts",
    )
    op.drop_table("voice_teach_back_attempts")
