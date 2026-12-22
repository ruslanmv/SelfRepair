"""VALIDATING stage: run the repaired workspace's tests.

For the foundation this is `make test` with a timeout. Full sandbox
integration (gVisor / Firecracker per design §2) is a later batch; until
then the worker container itself is the sandbox boundary.
"""
from __future__ import annotations

import asyncio
import uuid

from selfrepair.persistence.models import RepairState
from selfrepair.persistence.repositories import RepairsRepository
from selfrepair.state.machine import JobState
from selfrepair.worker.pipeline import StageContext, StageResult
from selfrepair.worker.saved_fix import run_tests, tests_message
from selfrepair.worker.stages.sandbox import workspace_for


async def validate_stage(ctx: StageContext) -> StageResult:
    result = await asyncio.to_thread(run_tests, workspace_for(ctx.job_id))
    passed = result["validated"]
    for record in ctx.extra.get("applied_repairs", []):
        await RepairsRepository(ctx.session).update_state(
            uuid.UUID(record["repair_id"]),
            RepairState.VALIDATED if passed else RepairState.FAILED,
            sandbox_result=result,
        )
    return StageResult(
        next_state=JobState.PUBLISHING if passed else JobState.FAILED_VALIDATION,
        message=tests_message(result),
        payload=result,
    )
