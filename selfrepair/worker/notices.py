"""Tells users in the console's bell how background work ended."""
from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select

from selfrepair.persistence.models import Job, JobEvent, Repo
from selfrepair.persistence.repositories.notifications import NotificationsRepository
from selfrepair.state.machine import JobState

logger = logging.getLogger(__name__)

_JOB_NOTICES = {
    JobState.COMPLETED: ("report_ready", "Scan finished"),
    JobState.AWAITING_REVIEW: ("action_needed", "Fix ready to review"),
    JobState.FAILED_VALIDATION: ("action_needed", "Fix failed its tests"),
    JobState.ESCALATED: ("action_needed", "Scan failed"),
}


def short_name(repo: Repo) -> str:
    return repo.full_name.rsplit("/", 1)[-1]


async def notify_job_end(sessionmaker: Any, job_id: uuid.UUID, state: JobState) -> None:
    """Best effort: a missing notice must not fail a finished job."""
    if state not in _JOB_NOTICES:
        return
    kind, title = _JOB_NOTICES[state]
    try:
        async with sessionmaker() as session:
            job = await session.get(Job, job_id)
            repo = await session.get(Repo, job.repo_id)
            message = (
                await session.execute(
                    select(JobEvent.message)
                    .where(JobEvent.job_id == job_id)
                    .order_by(JobEvent.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            await NotificationsRepository(session).notify(
                org_id=job.org_id, kind=kind, title=f"{title}: {short_name(repo)}",
                body=message, target_type="job", target_id=str(job_id),
            )
            await session.commit()
    except Exception:
        logger.warning("could not record a notification for job %s", job_id, exc_info=True)
