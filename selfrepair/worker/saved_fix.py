"""A fix stored on its ``repair`` row: apply it to a fresh clone, test, publish.

Working from the stored patch rather than the job's folder means it still works
after that folder is gone, and that a PR holds one fix even if the job made more.
"""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.git.publisher import PublishResult, publish_repair
from selfrepair.git.pull_requests import PublishError
from selfrepair.inventory.credentials import provider_token
from selfrepair.inventory.sources import git_access
from selfrepair.persistence.models import Repair, RepairState, Repo
from selfrepair.sdk.models import Finding, Patch, RepairPlan, Severity

_TEST_TIMEOUT = 600
# Tests are the repository's own code: they don't get the worker's settings,
# database address or keys.
_TEST_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "TERM")


def store_patch(patch: Patch, plan: RepairPlan, finding: Finding) -> dict[str, Any]:
    return {
        "diff": patch.diff,
        "files": list(patch.files_changed),
        "summary": plan.summary,
        "risk": plan.risk.value,
        "finding": {
            "kind": finding.kind,
            "severity": finding.severity.value,
            "file_path": finding.file_path,
            "line": finding.line,
            "message": finding.message,
            "cwe": finding.cwe,
            "cve": finding.cve,
        },
    }


def _load_patch(repair: Repair) -> tuple[Patch, RepairPlan, Finding]:
    saved = repair.patch or {}
    finding = Finding(
        **{**saved["finding"], "severity": Severity(saved["finding"]["severity"])}
    )
    files = tuple(saved["files"])
    plan = RepairPlan(
        fixer_id=repair.fixer_id, finding=finding, summary=saved["summary"],
        risk=Severity(saved["risk"]), files_touched=files,
    )
    patch = Patch(
        fixer_id=repair.fixer_id, finding_fingerprint=finding.fingerprint,
        diff=saved["diff"], files_changed=files, summary=saved["summary"],
    )
    return patch, plan, finding


def apply_diff(workspace: Path, diff: str) -> str | None:
    """Apply a diff; returns git's error, or None."""
    done = subprocess.run(
        ["git", "apply", "-"], input=diff.encode("utf-8"), cwd=workspace, capture_output=True
    )
    if done.returncode == 0:
        return None
    return done.stderr.decode("utf-8", errors="replace").strip() or "git apply failed"


def run_tests(workspace: Path) -> dict[str, Any]:
    """``make test`` when there is a Makefile, with the end of its output."""
    if not (workspace / "Makefile").is_file():
        return {"validated": True, "test_run": False}
    env = {k: os.environ[k] for k in _TEST_ENV if k in os.environ}
    try:
        done = subprocess.run(
            ["make", "test"], cwd=workspace, capture_output=True,
            timeout=_TEST_TIMEOUT, env=env,
        )
    except subprocess.TimeoutExpired:
        return {
            "validated": False, "test_run": True,
            "stderr_tail": f"stopped after {_TEST_TIMEOUT} seconds",
        }
    if done.returncode == 0:
        return {"validated": True, "test_run": True}
    return {
        "validated": False,
        "test_run": True,
        "stdout_tail": done.stdout.decode("utf-8", errors="replace")[-2000:],
        "stderr_tail": done.stderr.decode("utf-8", errors="replace")[-2000:],
    }


def tests_message(result: dict[str, Any]) -> str:
    if not result["test_run"]:
        return "no Makefile; skipping validation"
    return "tests passed" if result["validated"] else "tests failed"


def _prepare(repo: Repo, token: str | None, repair: Repair, workspace: Path) -> None:
    from selfrepair.worker.stages.clone import clone_repo

    try:
        clone_repo(repo, token, workspace)
    except RuntimeError as exc:
        raise PublishError(str(exc)[:500]) from exc
    if apply_diff(workspace, (repair.patch or {})["diff"]):
        raise PublishError(
            f"The fix no longer applies to {repo.default_branch}. Scan the repository again."
        )


async def validate_saved(session: AsyncSession, repair: Repair, repo: Repo) -> str:
    """Test the fix on today's code and record the result on the repair."""
    token = await provider_token(session, repo.org_id, repo.provider)

    def work(folder: str) -> dict[str, Any]:
        workspace = Path(folder)
        _prepare(repo, token, repair, workspace)
        return run_tests(workspace)

    with TemporaryDirectory(prefix="selfrepair-", ignore_cleanup_errors=True) as folder:
        result = await asyncio.to_thread(work, folder)
    repair.sandbox_result = result
    if repair.state not in {RepairState.PUBLISHED, RepairState.MERGED}:
        repair.state = RepairState.VALIDATED if result["validated"] else RepairState.FAILED
    return tests_message(result)


async def publish_saved(session: AsyncSession, repair: Repair, repo: Repo) -> PublishResult:
    """Open a draft PR holding just this fix. The caller checks the rules."""
    token = await provider_token(session, repo.org_id, repo.provider)
    if not token:
        raise PublishError(
            "Connect an account with write access first: Repos > Connect repo > "
            f"{repo.provider}."
        )
    patch, plan, finding = _load_patch(repair)
    slug = re.sub(r"[^a-z0-9]+", "-", finding.kind.lower()).strip("-")[:60] or "fix"

    def work(folder: str) -> PublishResult:
        workspace = Path(folder)
        _prepare(repo, token, repair, workspace)
        return publish_repair(
            workspace=workspace, patch=patch, plan=plan, finding=finding,
            provider=repo.provider, full_name=repo.full_name, token=token,
            push_env=git_access(repo.provider, repo.full_name, token)[1],
            branch_name=f"selfrepair/{slug}/{repair.id.hex[:12]}",
            base_branch=repo.default_branch,
        )

    with TemporaryDirectory(prefix="selfrepair-", ignore_cleanup_errors=True) as folder:
        result = await asyncio.to_thread(work, folder)
    repair.pr_url = result.pr_url
    repair.state = RepairState.PUBLISHED
    if result.signature is not None:
        repair.signed_commit_sha = result.commit_sha
    return result
