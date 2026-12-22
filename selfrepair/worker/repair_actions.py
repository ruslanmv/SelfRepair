"""Jobs started from a repair's page: publish its fix, or validate it again.

The outcome goes on the repair (``last_action``), on its job's timeline and to
the bell, so a failure is never only in the worker log.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.git.publisher import GitleaksTripped
from selfrepair.git.pull_requests import PublishError
from selfrepair.governance.repair_rules import BUSY, publish_blocker, rerun_blocker
from selfrepair.inventory.sources import SourceError
from selfrepair.persistence.models import Job, JobEvent, Repair, Repo
from selfrepair.persistence.repositories import RepairsRepository
from selfrepair.persistence.repositories.notifications import NotificationsRepository
from selfrepair.worker.notices import short_name
from selfrepair.worker.saved_fix import publish_saved, validate_saved

logger = logging.getLogger(__name__)

Work = Callable[[AsyncSession, Repair, Repo], Awaitable[str]]


def action(kind: str, status: str, message: str = "") -> dict[str, Any]:
    return {
        "kind": kind, "status": status, "message": message,
        "at": datetime.now(UTC).isoformat(),
    }


async def _publish(session: AsyncSession, repair: Repair, repo: Repo) -> str:
    return f"Draft PR opened: {(await publish_saved(session, repair, repo)).pr_url}"


async def publish_pr(ctx: dict[str, Any], repair_id: str) -> str:
    """Open a draft PR for an approved, validated fix."""
    return await _run(ctx, repair_id, "publish_pr", publish_blocker, _publish)


async def rerun_validation(ctx: dict[str, Any], repair_id: str) -> str:
    """Test a stored fix again on the current code."""
    return await _run(ctx, repair_id, "rerun_validation", rerun_blocker, validate_saved)


async def _run(
    ctx: dict[str, Any], repair_id: str, kind: str, blocker: Callable[..., str | None], work: Work
) -> str:
    key = uuid.UUID(repair_id)
    async with ctx["sessionmaker"]() as session:
        repair = await session.get(Repair, key)
        current = (repair.last_action or {}) if repair else {}
        # "running" is taken up again: the worker was restarted midway.
        if repair is None or current.get("kind") != kind or current.get("status") not in BUSY:
            return "ignored"
        repair.last_action = action(kind, "running")
        await session.commit()

        try:
            repair, job, repo = await _load(session, key)
            decisions = await RepairsRepository(session).policy_decisions(key)
            blocked = blocker(repair, job, repo, decisions)
            if blocked:
                raise PublishError(blocked)
            status, message = "done", await work(session, repair, repo)
            await session.flush()
        except Exception as exc:
            await session.rollback()
            known = isinstance(exc, PublishError | GitleaksTripped | SourceError)
            logger.warning("%s failed for repair %s", kind, repair_id, exc_info=not known)
            status = "failed"
            message = str(exc) if known else "Something went wrong. See the worker log."

        repair, job, repo = await _load(session, key)
        repair.last_action = action(kind, status, message)
        failed = status == "failed" or message == "tests failed"
        session.add(
            JobEvent(
                job_id=job.id, stage=job.state, level="error" if failed else "info",
                message=message, payload={"repair_id": repair_id, "action": kind},
            )
        )
        what = "Publishing" if kind == "publish_pr" else "Validation"
        await NotificationsRepository(session).notify(
            org_id=job.org_id,
            kind="action_needed" if failed else "report_ready",
            title=f"{what} {'failed' if failed else 'finished'}: {short_name(repo)}",
            body=message, target_type="repair", target_id=repair_id,
        )
        await session.commit()
        return status


async def _load(session: AsyncSession, key: uuid.UUID) -> tuple[Repair, Job, Repo]:
    repair = await session.get(Repair, key, populate_existing=True)
    job = await session.get(Job, repair.job_id, populate_existing=True)
    repo = await session.get(Repo, job.repo_id, populate_existing=True)
    return repair, job, repo
