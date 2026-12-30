"""REPAIRING stage: run each plan's fixer and apply the diff to the workspace."""
from __future__ import annotations

import hashlib
import logging

from selfrepair.fixers import default_registry
from selfrepair.persistence.models import RepairMode, RepairState
from selfrepair.persistence.repositories import (
    FindingsRepository,
    RepairsRepository,
)
from selfrepair.persistence.repositories.policies import PoliciesRepository
from selfrepair.sdk import RepoContext
from selfrepair.state.machine import JobState
from selfrepair.worker.pipeline import StageContext, StageResult
from selfrepair.worker.saved_fix import apply_diff, store_patch
from selfrepair.worker.stages.sandbox import workspace_for

logger = logging.getLogger(__name__)


async def repair_stage(ctx: StageContext) -> StageResult:
    plans = ctx.extra.get("plans", [])
    if not plans:
        return StageResult(
            next_state=JobState.COMPLETED,
            message="no plans to apply",
            payload={"applied": 0},
        )

    workspace = workspace_for(ctx.job_id)
    repo_ctx = RepoContext(
        workspace=workspace,
        full_name=str(ctx.repo_id),
        default_branch="main",
    )

    findings_repo = FindingsRepository(ctx.session)
    repairs_repo = RepairsRepository(ctx.session)
    registry = default_registry()

    applied: list[dict] = []
    for plan_record in plans:
        finding = plan_record["finding"]
        plan = plan_record["plan"]
        fixer_id = plan_record["fixer_id"]
        candidates = [
            f for f in registry.candidates_for(finding, repo_ctx)
            if f.id == fixer_id
        ]
        if not candidates:
            continue
        fixer = candidates[0]

        patch = fixer.apply(plan, repo_ctx)
        if not patch.diff:
            continue

        finding_row = await findings_repo.upsert_by_fingerprint(
            org_id=ctx.org_id,
            repo_id=ctx.repo_id,
            sha=ctx.extra.get("repo_sha"),
            finding=finding,
        )
        repair = await repairs_repo.create(
            finding_id=finding_row.id,
            job_id=ctx.job_id,
            fixer_id=fixer_id,
            mode=RepairMode.DETERMINISTIC,
        )
        repair.patch = store_patch(patch, plan, finding)
        repair.diff_sha = hashlib.sha256(patch.diff.encode("utf-8")).hexdigest()
        await PoliciesRepository(ctx.session).record_decision(
            repair_id=repair.id,
            rule_id=plan_record["policy_rule"],
            outcome=plan_record["policy_outcome"],
            requires_approval=plan_record["requires_approval"],
        )

        error = apply_diff(workspace, patch.diff)
        if error:
            logger.warning("git apply failed for repair %s: %s", repair.id, error)
            repair.state = RepairState.FAILED
            continue
        repair.state = RepairState.APPLIED
        applied.append(
            {
                "repair_id": str(repair.id),
                "fixer_id": fixer_id,
                "finding_kind": finding.kind,
                "files_changed": list(patch.files_changed),
                "plan": plan,
                "finding": finding,
                "patch": patch,
                "needs_approval": plan_record["requires_approval"],
            }
        )

    ctx.extra["applied_repairs"] = applied
    return StageResult(
        next_state=JobState.VALIDATING,
        message=f"{len(applied)} patch(es) applied",
        payload={"applied": len(applied)},
    )
