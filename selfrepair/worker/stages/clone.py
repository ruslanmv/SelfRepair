"""CLONING stage: shallow-clone the target repo into the per-job workspace."""
from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
from pathlib import Path

from selfrepair.inventory.credentials import provider_token
from selfrepair.inventory.sources import LOCAL, git_access
from selfrepair.persistence.models import Repo
from selfrepair.persistence.repositories import ReposRepository
from selfrepair.state.machine import JobState
from selfrepair.worker.pipeline import StageContext, StageResult
from selfrepair.worker.stages.sandbox import workspace_for

logger = logging.getLogger(__name__)


async def clone_stage(ctx: StageContext) -> StageResult:
    repos = ReposRepository(ctx.session)
    repo = await repos.get(ctx.repo_id)
    if repo is None:
        raise LookupError(f"repo {ctx.repo_id} not found")

    workspace = workspace_for(ctx.job_id)
    if (workspace / ".git").is_dir():
        # Resume case: refresh.
        shutil.rmtree(workspace)
        workspace.mkdir(parents=True, exist_ok=True)

    token = await provider_token(ctx.session, repo.org_id, repo.provider)
    sha = await asyncio.to_thread(clone_repo, repo, token, workspace)
    ctx.extra["repo_sha"] = sha

    return StageResult(
        next_state=JobState.ANALYZING,
        message=f"cloned {repo.full_name}@{sha[:8]}",
        payload={"sha": sha, "branch": repo.default_branch},
    )


def clone_repo(repo: Repo, token: str | None, workspace: Path) -> str:
    """Clone the default branch into an empty folder; returns the commit."""
    clone_url, env = git_access(repo.provider, repo.full_name, token)
    cmd = [
        "git", "clone",
        "--depth=1",
        "--branch", repo.default_branch,
        "--",
        clone_url,
        str(workspace),
    ]
    completed = subprocess.run(cmd, capture_output=True, env=env)
    if completed.returncode != 0:
        raise RuntimeError(
            "git clone failed: "
            + completed.stderr.decode("utf-8", errors="replace")
        )

    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=workspace, capture_output=True, check=True,
    ).stdout.decode().strip()
    if repo.provider == LOCAL:
        # The clone's origin is the user's own folder: nothing may push there.
        subprocess.run(
            ["git", "remote", "remove", "origin"],
            cwd=workspace, capture_output=True, check=True,
        )
    return sha
