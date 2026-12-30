"""PUBLISHING stage: open a draft PR, or leave the fixes for a person.

At most one PR per job, so CODEOWNERS aren't flooded (design §10); the other
fixes wait in Repairs with a Publish button. A fix that policy says needs
approval is never published here, and by default (`codeowners_required`) that
is every fix.
"""
from __future__ import annotations

import logging
import uuid

from selfrepair.git.publisher import GitleaksTripped
from selfrepair.git.pull_requests import PublishError
from selfrepair.governance.repair_rules import PR_PROVIDERS
from selfrepair.inventory.credentials import provider_token
from selfrepair.inventory.sources import LOCAL
from selfrepair.persistence.repositories import RepairsRepository, ReposRepository
from selfrepair.state.machine import JobState
from selfrepair.worker.pipeline import StageContext, StageResult
from selfrepair.worker.repair_actions import action
from selfrepair.worker.saved_fix import publish_saved

logger = logging.getLogger(__name__)

_MAX_LOCAL_DIFF = 20_000


async def publish_stage(ctx: StageContext) -> StageResult:
    applied = ctx.extra.get("applied_repairs", [])
    if not applied:
        return StageResult(
            next_state=JobState.COMPLETED,
            message="nothing to publish",
        )

    repo = await ReposRepository(ctx.session).get(ctx.repo_id)
    if repo is None:
        raise RuntimeError(f"repo {ctx.repo_id} not found")
    if repo.provider == LOCAL:
        # No remote to open a PR on, and the user's folder is never changed.
        return StageResult(
            next_state=JobState.COMPLETED,
            message=f"{len(applied)} fix(es) prepared; your local folder was not changed",
            payload={
                "fixes": [
                    {
                        "finding": r["finding_kind"],
                        "files": r["files_changed"],
                        "diff": r["patch"].diff[:_MAX_LOCAL_DIFF],
                    }
                    for r in applied
                ]
            },
        )

    ready = [r for r in applied if not r["needs_approval"]]
    token = await provider_token(ctx.session, repo.org_id, repo.provider)
    if not ready or not token or repo.provider not in PR_PROVIDERS:
        return StageResult(
            next_state=JobState.AWAITING_REVIEW,
            message=f"{len(applied)} fix(es) ready to review in Repairs",
            payload={"repairs": [r["repair_id"] for r in applied]},
        )

    repair = await RepairsRepository(ctx.session).get(uuid.UUID(ready[0]["repair_id"]))
    if repair is None:
        raise RuntimeError("the fix to publish is missing")
    try:
        result = await publish_saved(ctx.session, repair, repo)
    except GitleaksTripped as exc:
        logger.error("gitleaks tripped: %s", exc)
        return StageResult(
            next_state=JobState.ESCALATED,
            message=f"gitleaks tripped: {exc}",
        )
    except PublishError as exc:
        # The fix is good; only opening the PR failed (say, a read-only token).
        repair.last_action = action("publish_pr", "failed", str(exc))
        return StageResult(
            next_state=JobState.AWAITING_REVIEW,
            message=f"{len(applied)} fix(es) ready in Repairs; no PR was opened: {exc}",
            payload={"repairs": [r["repair_id"] for r in applied]},
        )
    return StageResult(
        next_state=JobState.AWAITING_REVIEW,
        message=f"Draft PR opened: {result.pr_url}",
        payload={
            "branch": result.branch,
            "commit_sha": result.commit_sha,
            "pr_url": result.pr_url,
            "signed": result.signature is not None,
        },
    )
