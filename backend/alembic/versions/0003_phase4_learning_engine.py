"""Phase 4 schema: learning evaluation details, question_type, and spaced repetition review situations.

Revision ID: 0003_phase4_learning
Revises: 0002_phase3_celery
Create Date: 2026-12-28
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_phase4_learning"
down_revision = "0002_phase3_celery"
branch_labels = None
depends_on = None

JSONBType = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column(
        "recall_questions",
        sa.Column("question_type", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "recall_attempts",
        sa.Column("evaluation_details", JSONBType, nullable=True),
    )
    op.add_column(
        "case_responses",
        sa.Column("evaluation_details", JSONBType, nullable=True),
    )
    op.add_column(
        "review_schedules",
        sa.Column("pending_situation", JSONBType, nullable=True),
    )
    op.add_column(
        "review_history",
        sa.Column("situation_title", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "review_history",
        sa.Column("situation_scenario", sa.Text(), nullable=True),
    )
    op.add_column(
        "review_history",
        sa.Column("challenge_question", sa.Text(), nullable=True),
    )
    op.add_column(
        "review_history",
        sa.Column("user_response", sa.Text(), nullable=True),
    )
    op.add_column(
        "review_history",
        sa.Column("ai_feedback", sa.Text(), nullable=True),
    )
    op.add_column(
        "review_history",
        sa.Column("score", sa.Float(), nullable=True),
    )
    op.add_column(
        "review_history",
        sa.Column("interval_days_after", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("review_history", "interval_days_after")
    op.drop_column("review_history", "score")
    op.drop_column("review_history", "ai_feedback")
    op.drop_column("review_history", "user_response")
    op.drop_column("review_history", "challenge_question")
    op.drop_column("review_history", "situation_scenario")
    op.drop_column("review_history", "situation_title")
    op.drop_column("review_schedules", "pending_situation")
    op.drop_column("case_responses", "evaluation_details")
    op.drop_column("recall_attempts", "evaluation_details")
    op.drop_column("recall_questions", "question_type")
