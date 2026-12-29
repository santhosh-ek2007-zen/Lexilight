"""Repair only unambiguous StoryBible version drift.

Revision ID: 0004_repair_story_versions
Revises: 0003_phase4_learning
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_repair_story_versions"
down_revision = "0003_phase4_learning"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A repair is safe only when the complete history is contiguous from 0 and
    # the Bible is not ahead of that history. Ambiguous rows are intentionally
    # left unchanged for manual review via diagnose_story_state_consistency.py.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """
            SELECT sb.id, sb.state_version, MAX(ss.version) AS latest_version,
                   COUNT(ss.version) AS state_count,
                   COUNT(DISTINCT ss.version) AS distinct_versions,
                   MIN(ss.version) AS first_version,
                   COUNT(CASE WHEN ss.version > 0 AND se.status = 'validated'
                              THEN 1 END) AS validated_higher_states
            FROM story_bibles sb
            LEFT JOIN story_states ss ON ss.story_bible_id = sb.id
            LEFT JOIN story_episodes se ON se.id = ss.last_validated_episode_id
            GROUP BY sb.id, sb.state_version
            """
        )
    ).mappings()
    for row in rows:
        latest = row["latest_version"]
        if latest is None:
            continue
        is_contiguous = (
            row["first_version"] == 0
            and row["state_count"] == row["distinct_versions"]
            and row["state_count"] == latest + 1
            and row["state_version"] <= latest
            and row["validated_higher_states"] == latest
        )
        if is_contiguous and row["state_version"] != latest:
            bind.execute(
                sa.text(
                    "UPDATE story_bibles SET state_version = :latest WHERE id = :bible_id"
                ),
                {"latest": latest, "bible_id": row["id"]},
            )


def downgrade() -> None:
    # The previous value is not recoverable without a history table. No schema
    # is changed, and repaired rows are intentionally not reverted blindly.
    pass
