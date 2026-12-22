"""AI Reviews on a real PostgreSQL: many workers at once still review a commit once.

Row locks and unique indexes do the work, and SQLite can't show that. Skipped
unless `SELFREPAIR_TEST_DATABASE_URL` is set; see `test_review_postgres.py`.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from selfrepair.ai_reviews import service
from selfrepair.ai_reviews.settings import save_settings
from selfrepair.persistence.ai_review_models import AIReview, AIReviewRequest
from selfrepair.persistence.models import Org, Repo
from tests.integration.test_review_postgres import (  # noqa: F401 - pytest fixture and skip mark
    migrated_url,
    pytestmark,
)


def _event(sha: str) -> dict:
    created = (datetime.now(UTC) + timedelta(minutes=1)).isoformat()
    return {
        "action": "synchronize", "repository": {"full_name": "acme/api"},
        "pull_request": {
            "number": 7, "title": "T", "state": "open", "draft": False, "created_at": created,
            "user": {"login": "ana", "type": "User"},
            "head": {"sha": sha, "ref": "x"}, "base": {"sha": "0" * 40, "ref": "main"},
        },
    }


async def test_parallel_events_and_workers_do_not_duplicate(migrated_url) -> None:  # noqa: F811, ANN001
    engine = create_async_engine(migrated_url.set(drivername="postgresql+asyncpg"), pool_size=20)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as s:
            org = Org(name=f"o-{uuid.uuid4().hex[:6]}")
            s.add(org)
            await s.flush()
            repo = Repo(org_id=org.id, provider="github", full_name="acme/api")
            s.add(repo)
            await s.flush()
            await save_settings(s, org.id, {"enabled": True}, {repo.id: True})
            await s.commit()

        async def send(sha: str) -> int:
            return await service.handle_webhook(sessions, None, "github", _event(sha))

        # The same first event, delivered to ten workers together.
        assert sum(await asyncio.gather(*(send("a" * 40) for _ in range(10)))) == 1
        # Then ten different pushes at the same moment, before the review starts.
        await asyncio.gather(*(send(f"{i:x}" * 40) for i in range(1, 10)))
        async with sessions() as s:
            requests = (await s.execute(select(AIReviewRequest))).scalars().all()
            queued = (
                await s.execute(select(AIReview).where(AIReview.status == "queued"))
            ).scalars().all()
        assert len(requests) == 1 and len(queued) == 1
        assert queued[0].head_sha == requests[0].head_sha

        # Ten workers take the same job. Only one gets to read from the provider.
        reads = []

        class Reader:
            async def fetch(self, number: int) -> None:
                reads.append(number)
                raise service.ReadError("stop here")

        ctx = {"sessionmaker": sessions, "ai_review_reader": lambda _repo: Reader()}
        done = await asyncio.gather(
            *(service.run_review(ctx, str(queued[0].id)) for _ in range(10))
        )
        assert sorted(done) == ["failed"] + ["ignored"] * 9 and reads == [7]
    finally:
        await engine.dispose()
