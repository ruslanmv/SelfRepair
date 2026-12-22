"""Publisher: turns a patched clone into a draft PR.

Flow:
    1. Run gitleaks against the workspace; abort on hit.
    2. Commit on a branch.
    3. Sign the commit blob via Sigstore (best-effort).
    4. Push the branch with the organization's own token.
    5. Open a draft PR and request the CODEOWNERS of the touched files.

This is the only code that writes to the remote git host. The base branch is
never pushed to.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from selfrepair.git.codeowners import (
    find_codeowners,
    owners_for,
    parse as parse_codeowners,
)
from selfrepair.git.gitleaks import scan_repo as gitleaks_scan
from selfrepair.git.pr_builder import PRBodyContext, render_pr_body
from selfrepair.git.pull_requests import PublishError, open_draft
from selfrepair.git.sigstore import Signature, sign_blob
from selfrepair.sdk.models import Finding, Patch, RepairPlan

_IDENTITY = ["-c", "user.name=SelfRepair", "-c", "user.email=selfrepair@localhost"]


class GitleaksTripped(RuntimeError):
    """Raised when gitleaks finds a secret in the diff. Abort the repair."""


@dataclass(frozen=True)
class PublishResult:
    branch: str
    commit_sha: str
    pr_url: str
    signature: Signature | None


def publish_repair(
    *,
    workspace: Path,
    patch: Patch,
    plan: RepairPlan,
    finding: Finding,
    provider: str,
    full_name: str,
    token: str,
    push_env: dict[str, str],
    branch_name: str,
    base_branch: str,
) -> PublishResult:
    """Commit the workspace's changes, push them and open a draft PR.

    ``push_env`` carries the token to git (see ``inventory.sources.git_access``).
    """
    if branch_name == base_branch:
        raise PublishError("Refusing to publish to the base branch.")
    scan = gitleaks_scan(workspace)
    if scan.findings:
        secrets = ", ".join(
            f"{f.file_path}:{f.line} ({f.rule_id})" for f in scan.findings
        )
        raise GitleaksTripped(f"secrets detected in the repository: {secrets}")

    _git(["checkout", "-B", branch_name], cwd=workspace)
    _git(["add", "-A"], cwd=workspace)
    message = (
        f"fix: {plan.summary}\n\n"
        f"Finding: {finding.kind}\n"
        f"Fixer: {plan.fixer_id}"
    )
    # Never the identity configured on the worker's machine.
    _git([*_IDENTITY, "commit", "-m", message], cwd=workspace)
    commit_sha = _git(["rev-parse", "HEAD"], cwd=workspace)

    blob_path = workspace / ".selfrepair-commit.txt"
    blob_path.write_text(commit_sha, encoding="utf-8")
    signature = sign_blob(blob_path)
    blob_path.unlink(missing_ok=True)

    reviewers: tuple[str, ...] = ()
    codeowners_path = find_codeowners(workspace)
    if codeowners_path:
        rules = parse_codeowners(codeowners_path.read_text(encoding="utf-8"))
        reviewers = tuple(sorted(owners_for(list(patch.files_changed), rules)))

    # The branch name is unique to this repair, so if it is already there an
    # interrupted run pushed this same patch.
    existing = _git(["ls-remote", "origin", f"refs/heads/{branch_name}"], cwd=workspace, env=push_env)
    if existing:
        commit_sha = existing.split()[0]
    else:
        _git(["push", "origin", f"HEAD:refs/heads/{branch_name}"], cwd=workspace, env=push_env)

    body = render_pr_body(
        PRBodyContext(
            finding=finding,
            plan=plan,
            files_changed=patch.files_changed,
            summary=plan.summary,
            rationale=plan.summary,
            commit_sha=commit_sha,
            provenance={
                "builder": "selfrepair",
                "run_id": "n/a",
                "run_url": "",
                "materials_hash": commit_sha,
                "signed": signature is not None,
            },
        )
    )
    pr_url = open_draft(
        provider, full_name, token,
        head=branch_name, base=base_branch,
        title=f"fix: {plan.summary}"[:240], body=body, reviewers=reviewers,
    )
    return PublishResult(
        branch=branch_name, commit_sha=commit_sha, pr_url=pr_url, signature=signature
    )


def _git(args: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, env=env, timeout=300)
    if done.returncode != 0:
        verb = next((a for a in args if a in {"commit", "push", "ls-remote"}), args[0])
        detail = done.stderr.decode("utf-8", errors="replace").strip()[-300:]
        hint = " The access token may be read-only." if verb == "push" else ""
        raise PublishError(f"git {verb} failed.{hint} {detail}")
    return done.stdout.decode("utf-8", errors="replace").strip()
