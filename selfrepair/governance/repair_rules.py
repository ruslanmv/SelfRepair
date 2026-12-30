"""When a stored fix may be validated again or published.

The API uses these to answer at once and the console to disable a button; the
worker checks them again right before acting. Each returns why not, or None.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from selfrepair.persistence.models import Job, PolicyDecision, Repair, RepairState, Repo
from selfrepair.state.machine import JobState

PR_PROVIDERS = frozenset({"github", "gitlab"})
BUSY = frozenset({"queued", "running"})
# After this, an unfinished action is taken as lost (e.g. the worker was stopped).
_ACTION_TIMEOUT = timedelta(minutes=45)

_FINISHED_JOBS = frozenset(
    {
        JobState.AWAITING_REVIEW, JobState.COMPLETED, JobState.FAILED_VALIDATION,
        JobState.ESCALATED, JobState.MERGED, JobState.CLOSED, JobState.STALE,
    }
)


def _latest(decisions: Sequence[PolicyDecision]) -> PolicyDecision | None:
    # Ids are random, so only the time orders them.
    dated = [d for d in decisions if d.decided_at is not None]
    return max(dated, key=lambda d: d.decided_at, default=None)


def action_in_progress(repair: Repair) -> bool:
    action = repair.last_action or {}
    if action.get("status") not in BUSY:
        return False
    return datetime.now(UTC) - datetime.fromisoformat(action["at"]) < _ACTION_TIMEOUT


def rerun_blocker(
    repair: Repair, job: Job, repo: Repo, decisions: Sequence[PolicyDecision]
) -> str | None:
    if repo.archived_at is not None:
        return "This repository was removed. Restore it first."
    if not repair.patch:
        return "This fix was made before fixes were saved. Scan the repository again."
    if job.state not in _FINISHED_JOBS:
        return "The scan that made this fix is still running."
    latest = _latest(decisions)
    if latest is not None and latest.outcome == "deny":
        return "This fix was rejected."
    return None


def publish_blocker(
    repair: Repair, job: Job, repo: Repo, decisions: Sequence[PolicyDecision]
) -> str | None:
    if repo.provider == "local":
        return "This is a local folder, so there is nowhere to open a PR. Copy the fix from Diff."
    if repo.provider not in PR_PROVIDERS:
        return "Publishing works for GitHub and GitLab only."
    if repair.pr_url:
        return "A PR is already open for this fix."
    blocked = rerun_blocker(repair, job, repo, decisions)
    if blocked:
        return blocked
    if repair.state != RepairState.VALIDATED:
        return "Its validation hasn't passed. Rerun validation first."
    latest = _latest(decisions)
    if latest is None or (latest.requires_approval and latest.outcome != "allow"):
        return "Approve this fix first."
    return None
