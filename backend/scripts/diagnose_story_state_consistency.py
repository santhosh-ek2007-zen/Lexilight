"""Read-only StoryBible/StoryState consistency report.

Usage: python scripts/diagnose_story_state_consistency.py [story_bible_id]
"""

from __future__ import annotations

import json
import sys
import uuid

from sqlalchemy import func, select

from app.core.config import Settings
from app.db.session import create_db_engine, create_session_factory
from app.models.story import StoryBible, StoryEpisode, StoryState


def build_report(db, bible_id: uuid.UUID | None = None) -> list[dict]:
    query = select(StoryBible).order_by(StoryBible.id)
    if bible_id is not None:
        query = query.where(StoryBible.id == bible_id)

    report: list[dict] = []
    for bible in db.scalars(query).all():
        states = db.scalars(
            select(StoryState)
            .where(StoryState.story_bible_id == bible.id)
            .order_by(StoryState.version)
        ).all()
        versions = [state.version for state in states]
        latest = states[-1] if states else None
        latest_episode = (
            db.scalar(select(StoryEpisode).where(StoryEpisode.id == latest.last_validated_episode_id))
            if latest is not None and latest.last_validated_episode_id is not None
            else None
        )
        report.append(
            {
                "story_bible_id": str(bible.id),
                "book_id": str(bible.book_id),
                "current_state_version": bible.state_version,
                "latest_state_version": latest.version if latest else None,
                "state_count": len(states),
                "versions_sequential_from_zero": versions == list(range(len(versions))),
                "latest_state_linked_to_validated_episode": bool(
                    latest_episode is not None and latest_episode.status == "validated"
                ),
                "duplicate_versions": sorted({v for v in versions if versions.count(v) > 1}),
                "state_version_matches_latest": (
                    bible.state_version == latest.version if latest else bible.state_version == 0
                ),
            }
        )
    return report


def main() -> None:
    bible_id = uuid.UUID(sys.argv[1]) if len(sys.argv) > 1 else None
    settings = Settings.from_env()
    factory = create_session_factory(create_db_engine(settings.database_url))
    with factory() as db:
        print(json.dumps(build_report(db, bible_id), indent=2, sort_keys=True, default=str))


if __name__ == "__main__":
    main()
