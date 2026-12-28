"""Phase 3 schema: Celery job tracking, idempotency, retries, and story state OCC.

Revision ID: 0002_phase3_celery
Revises: 0001_initial_phase2
Create Date: 2026-12-28
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_phase3_celery"
down_revision = "0001_initial_phase2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "processing_jobs",
        sa.Column("celery_task_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "processing_jobs",
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "processing_jobs",
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "processing_jobs",
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
    )
    op.create_index(
        "ix_processing_jobs_celery_task_id",
        "processing_jobs",
        ["celery_task_id"],
        unique=False,
    )
    op.create_index(
        "ix_processing_jobs_idempotency_key",
        "processing_jobs",
        ["idempotency_key"],
        unique=True,
    )
    op.alter_column(
        "processing_jobs",
        "status",
        existing_type=sa.String(length=30),
        server_default="pending",
    )

    op.add_column(
        "story_bibles",
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("story_bibles", "state_version")
    op.alter_column(
        "processing_jobs",
        "status",
        existing_type=sa.String(length=30),
        server_default="queued",
    )
    op.drop_index("ix_processing_jobs_idempotency_key", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_celery_task_id", table_name="processing_jobs")
    op.drop_column("processing_jobs", "max_retries")
    op.drop_column("processing_jobs", "retry_count")
    op.drop_column("processing_jobs", "idempotency_key")
    op.drop_column("processing_jobs", "celery_task_id")
