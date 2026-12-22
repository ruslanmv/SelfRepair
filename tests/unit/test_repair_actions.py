"""Publishing a fix, validating it again, and commenting on issues.

Git is real, against a folder standing in for the remote. GitHub's API is a
mock transport; nothing here reaches the network.
"""
from __future__ import annotations

import inspect
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from selfrepair.connectors.service import encrypt
from selfrepair.git import publisher, pull_requests
from selfrepair.issues import comments
from selfrepair.persistence.connector_models import ServiceConnection
from selfrepair.persistence.console_models import Notification
from selfrepair.persistence.models import (
    ExternalIssue,
    ExternalIssueAction,
    Finding as FindingRow,
    Job,
    JobEvent,
    Repair,
    Repo,
)
from selfrepair.persistence.repositories import FindingsRepository
from selfrepair.sdk.models import Finding, Severity
from selfrepair.state.machine import JobState
from selfrepair.worker import saved_fix
from selfrepair.worker.main import WorkerSettings, build_pipeline, process_job
from selfrepair.worker.repair_actions import action, publish_pr, rerun_validation
from selfrepair.worker.stages import clone as clone_mod

BASE = "trunk"


def git(repo: Path, *args: str) -> str:
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(
        ["git", "-C", str(repo), *ident, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A bare repository in place of GitHub, and GitHub's PR API in place of the real one."""
    work, bare = tmp_path / "work", tmp_path / "remote.git"
    work.mkdir()
    git(work, "init", "-q", "-b", BASE)
    (work / "a.txt").write_text("one\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "one")
    git(tmp_path, "clone", "-q", "--bare", str(work), str(bare))

    def access(_provider, _name, _token):
        import os

        return str(bare), dict(os.environ)

    monkeypatch.setattr(clone_mod, "git_access", access)
    monkeypatch.setattr(saved_fix, "git_access", access)
    monkeypatch.setattr(clone_mod, "workspace_for", _folders(tmp_path))
    for name in ("analyze", "scan", "plan", "repair", "validate"):
        module = __import__(f"selfrepair.worker.stages.{name}", fromlist=["x"])
        monkeypatch.setattr(module, "workspace_for", _folders(tmp_path), raising=False)

    async def upsert(self, *, org_id, repo_id, sha, finding):
        # The real one is a Postgres upsert, which SQLite can't run.
        stmt = select(FindingRow).where(FindingRow.fingerprint == finding.fingerprint)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = FindingRow(
                org_id=org_id, repo_id=repo_id, fingerprint=finding.fingerprint,
                kind=finding.kind, severity=finding.severity.value,
            )
            self._session.add(row)
            await self._session.flush()
        return row

    async def no_redis(*_args):
        pass

    monkeypatch.setattr(FindingsRepository, "upsert_by_fingerprint", upsert)
    monkeypatch.setattr("selfrepair.api.events.publish_job_event", no_redis)

    state = SimpleNamespace(bare=bare, work=work, calls=[], open=[], status=201)

    def github(request: httpx.Request) -> httpx.Response:
        import json

        assert request.url.host == "api.github.com"
        assert request.headers["authorization"] == "Bearer gh-token"
        if request.method == "GET":
            return httpx.Response(200, json=state.open)
        body = json.loads(request.content)
        state.calls.append(body)
        if state.status != 201:
            return httpx.Response(state.status, json={"message": "nope"})
        pr = {"html_url": "https://github.com/acme/app/pull/7", "number": 7, "draft": True}
        state.open = [pr]
        return httpx.Response(201, json=pr)

    def open_draft(*args, **kw):
        return pull_requests.open_draft(*args, **kw, transport=httpx.MockTransport(github))

    monkeypatch.setattr(publisher, "open_draft", open_draft)
    return state


def _folders(tmp_path):
    def folder(job_id):
        path = tmp_path / "jobs" / str(job_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    return folder


FINDING = Finding(
    kind="health_test_missing", severity=Severity.LOW, file_path="tests/test_health.py",
    line=1, message="no health test",
)


async def scan(console, monkeypatch, remote, *, provider="github", token=True):
    """Run a whole job, with a scanner that reports one fixable finding."""
    from selfrepair.worker.stages import scan as scan_mod

    monkeypatch.setattr(scan_mod, "discover_scanners", lambda: [SimpleNamespace(id="s")])
    monkeypatch.setattr(
        scan_mod, "run_scanner",
        lambda *_a, **_kw: SimpleNamespace(
            returncode=0, stderr="", sarif_result=SimpleNamespace(findings=(FINDING,))
        ),
    )
    async with console.sessions() as s:
        name = str(remote.work) if provider == "local" else "acme/app"
        repo = Repo(org_id=console.org, provider=provider, full_name=name, default_branch=BASE)
        s.add(repo)
        await s.flush()
        job = Job(org_id=console.org, repo_id=repo.id, state=JobState.QUEUED, trigger="manual")
        s.add(job)
        await s.commit()
        if token:
            await connect(console, provider)
    ctx = {"sessionmaker": console.sessions, "pipeline": build_pipeline()}
    state = await process_job(ctx, str(job.id))
    async with console.sessions() as s:
        last = (
            await s.execute(select(JobEvent).order_by(JobEvent.id.desc()).limit(1))
        ).scalar_one()
        repair = (await s.execute(select(Repair))).scalar_one_or_none()
        assert repair is not None, f"{state}: {last.message}"
    return SimpleNamespace(state=state, repair=repair, job=job, repo=repo, last=last, ctx=ctx)


async def connect(console, provider):
    async with console.sessions() as s:
        s.add(ServiceConnection(
            org_id=console.org, provider=provider, base_url="", status="ok",
            secret_enc=encrypt("gh-token"),
        ))
        await s.commit()


async def reload(console, model, key):
    async with console.sessions() as s:
        return await s.get(model, key)


async def update(console, model, key, **values):
    async with console.sessions() as s:
        row = await s.get(model, key)
        for name, value in values.items():
            setattr(row, name, value)
        await s.commit()


async def bell(console):
    async with console.sessions() as s:
        stmt = select(Notification).where(Notification.user_id == console.admin)
        return [n.title for n in (await s.execute(stmt.order_by(Notification.id))).scalars()]


def branches(remote):
    return git(remote.bare, "for-each-ref", "--format=%(refname:short)").splitlines()


def test_the_three_jobs_have_worker_functions():
    names = {f.__name__ for f in WorkerSettings.functions}
    assert {"publish_pr", "rerun_validation", "post_external_issue_comment"} <= names
    for job in (publish_pr, rerun_validation, comments.post_external_issue_comment):
        inspect.signature(job).bind({}, "id")


# ----------------------------- a whole scan job -----------------------------


async def test_by_default_nothing_is_pushed_before_a_person_approves(
    console, monkeypatch, remote
):
    run = await scan(console, monkeypatch, remote)
    assert run.state == "awaiting_review", run.last.message
    assert run.repair.state == "validated"
    assert (remote.calls, branches(remote)) == ([], [BASE])
    url = f"/v1/repairs/{run.repair.id}"
    res = await console.http.post(f"{url}/publish-pr")
    assert res.json()["detail"] == "Approve this fix first."


def allow_automatic(remote):
    (remote.work / ".selfrepair.yml").write_text("codeowners_required: false\n")
    git(remote.work, "add", ".")
    git(remote.work, "commit", "-q", "-m", "config")
    git(remote.work, "push", "-q", str(remote.bare), BASE)


async def test_a_scan_opens_a_draft_pr_with_the_fix(console, monkeypatch, remote):
    allow_automatic(remote)
    run = await scan(console, monkeypatch, remote)
    assert run.state == "awaiting_review", run.last.message
    assert run.repair.state == "published"
    assert run.repair.pr_url == "https://github.com/acme/app/pull/7"
    (pr,) = remote.calls
    assert (pr["draft"], pr["base"]) == (True, BASE)
    assert pr["head"].startswith("selfrepair/health-test-missing/")
    changed = git(remote.bare, "diff", "--name-only", BASE, pr["head"])
    assert changed == "tests/test_health.py"
    author = git(remote.bare, "log", "-1", "--format=%an <%ae>", pr["head"])
    assert author == "SelfRepair <selfrepair@localhost>"
    assert await bell(console) == ["Fix ready to review: app"]


async def test_a_local_folder_job_ends_and_never_publishes(console, monkeypatch, remote, tmp_path):
    monkeypatch.setenv("SELFREPAIR_LOCAL_REPO_ROOTS", str(tmp_path))
    before = git(remote.work, "for-each-ref")
    run = await scan(console, monkeypatch, remote, provider="local", token=False)
    assert run.state == "completed", run.last.message
    assert run.repair.patch["diff"]
    assert remote.calls == []
    assert git(remote.work, "for-each-ref") == before
    assert git(remote.work, "status", "--porcelain") == ""
    res = await console.http.post(f"/v1/repairs/{run.repair.id}/publish-pr")
    assert res.status_code == 409
    assert "local folder" in res.json()["detail"]


async def test_without_a_token_the_fix_waits(console, monkeypatch, remote):
    allow_automatic(remote)
    run = await scan(console, monkeypatch, remote, token=False)
    assert run.state == "awaiting_review"
    assert run.repair.state == "validated"
    assert (remote.calls, branches(remote)) == ([], [BASE])
    res = await console.http.post(f"/v1/repairs/{run.repair.id}/publish-pr")
    assert res.status_code == 409
    assert "Connect an account" in res.json()["detail"]
    assert console.jobs == []


async def test_a_refused_pr_keeps_the_fix_and_says_why(console, monkeypatch, remote):
    allow_automatic(remote)
    remote.status = 403
    run = await scan(console, monkeypatch, remote)
    assert run.state == "awaiting_review"
    assert run.repair.state == "validated"
    assert "write access" in run.repair.last_action["message"]
    assert "write access" in run.last.message


# ------------------------------- publish a PR -------------------------------


async def waiting_fix(console, monkeypatch, remote):
    run = await scan(console, monkeypatch, remote, token=False)
    await connect(console, "github")
    url = f"/v1/repairs/{run.repair.id}/approve"
    assert (await console.http.post(url, json={})).status_code == 200
    return run


async def test_publish_button_opens_the_draft_pr(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    url = f"/v1/repairs/{run.repair.id}"
    assert (await console.http.post(f"{url}/publish-pr")).status_code == 202
    assert console.jobs == [("publish_pr", str(run.repair.id))]
    body = (await console.http.get(url)).json()
    assert body["last_action"]["status"] == "queued"
    # A second click while it is waiting starts nothing.
    assert (await console.http.post(f"{url}/publish-pr")).status_code == 409
    assert len(console.jobs) == 1

    assert await publish_pr(run.ctx, str(run.repair.id)) == "done"
    body = (await console.http.get(url)).json()
    assert body["pr_url"] == "https://github.com/acme/app/pull/7"
    assert body["last_action"]["status"] == "done"
    assert "already open" in body["blockers"]["publish_pr"]
    assert (await bell(console))[-1] == "Publishing finished: app"
    # Delivered again by the queue: nothing more happens.
    assert await publish_pr(run.ctx, str(run.repair.id)) == "ignored"
    assert len(remote.calls) == 1


async def test_a_restarted_publish_reuses_the_branch_and_pr(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    key = run.repair.id
    await update(console, Repair, key, last_action=action("publish_pr", "running"))
    assert await publish_pr(run.ctx, str(key)) == "done"
    heads = branches(remote)
    # As if the worker had stopped right before saving.
    await update(console, Repair, key, pr_url=None, state="validated",
                 last_action=action("publish_pr", "running"))
    assert await publish_pr(run.ctx, str(key)) == "done"
    assert branches(remote) == heads
    assert len(remote.calls) == 1


async def test_a_failed_publish_is_visible(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    remote.status = 403
    await console.http.post(f"/v1/repairs/{run.repair.id}/publish-pr")
    assert await publish_pr(run.ctx, str(run.repair.id)) == "failed"
    repair = await reload(console, Repair, run.repair.id)
    assert repair.last_action["status"] == "failed"
    assert "write access" in repair.last_action["message"]
    assert (await bell(console))[-1] == "Publishing failed: app"
    async with console.sessions() as s:
        event = (
            await s.execute(select(JobEvent).order_by(JobEvent.id.desc()).limit(1))
        ).scalar_one()
    assert (event.level, event.message) == ("error", repair.last_action["message"])


async def test_unexpected_errors_do_not_leak_details(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    await console.http.post(f"/v1/repairs/{run.repair.id}/publish-pr")

    def boom(**_kw):
        raise ValueError("s3cret")

    monkeypatch.setattr(saved_fix, "publish_repair", boom)
    assert await publish_pr(run.ctx, str(run.repair.id)) == "failed"
    repair = await reload(console, Repair, run.repair.id)
    assert repair.last_action["message"] == "Something went wrong. See the worker log."


async def test_rejected_or_unapproved_fixes_are_not_published(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    url = f"/v1/repairs/{run.repair.id}"
    assert (await console.http.post(f"{url}/reject", json={})).status_code == 200
    res = await console.http.post(f"{url}/publish-pr")
    assert (res.status_code, res.json()["detail"]) == (409, "This fix was rejected.")
    # The worker checks again: rejected after it was queued.
    await update(console, Repair, run.repair.id, last_action=action("publish_pr", "queued"))
    assert await publish_pr(run.ctx, str(run.repair.id)) == "failed"
    assert remote.calls == []

    from selfrepair.persistence.models import PolicyDecision

    async with console.sessions() as s:
        s.add(PolicyDecision(
            repair_id=run.repair.id, rule_id="risk.high", outcome="review",
            requires_approval=True, decided_at=datetime.now(UTC),
        ))
        await s.commit()
    await update(console, Repair, run.repair.id, state="validated")
    res = await console.http.post(f"{url}/publish-pr")
    assert res.json()["detail"] == "Approve this fix first."
    assert (await console.http.post(f"{url}/approve", json={})).status_code == 200
    assert (await console.http.post(f"{url}/publish-pr")).status_code == 202


async def test_older_fixes_and_running_jobs_are_refused(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    url = f"/v1/repairs/{run.repair.id}/publish-pr"
    await update(console, Job, run.job.id, state=JobState.VALIDATING)
    assert "still running" in (await console.http.post(url)).json()["detail"]
    await update(console, Job, run.job.id, state=JobState.AWAITING_REVIEW)
    await update(console, Repair, run.repair.id, patch=None)
    assert "Scan the repository again" in (await console.http.post(url)).json()["detail"]


async def test_only_reviewers_of_the_organization_can_act(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    url = f"/v1/repairs/{run.repair.id}"
    console.who.user = console.viewer
    for verb in ("publish-pr", "rerun-validation", "approve", "reject"):
        assert (await console.http.post(f"{url}/{verb}", json={})).status_code == 403
    console.who.user, console.who.org = console.stranger, console.other
    assert (await console.http.post(f"{url}/publish-pr")).status_code == 404
    console.who.user, console.who.org = console.reviewer, console.org
    assert (await console.http.post(f"{url}/publish-pr")).status_code == 202


async def test_no_queue_is_an_error_not_a_promise(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    console.app.state.queue = None
    url = f"/v1/repairs/{run.repair.id}"
    assert (await console.http.post(f"{url}/publish-pr")).status_code == 503
    assert (await console.http.get(url)).json()["last_action"]["status"] == "failed"


async def test_a_lost_action_can_be_started_again(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    old = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    await update(console, Repair, run.repair.id,
                 last_action={**action("publish_pr", "running"), "at": old})
    assert (await console.http.post(f"/v1/repairs/{run.repair.id}/publish-pr")).status_code == 202


# ------------------------------ rerun validation ------------------------------


def push_makefile(remote, recipe):
    (remote.work / "Makefile").write_text(f"test:\n\t{recipe}\n")
    git(remote.work, "add", ".")
    git(remote.work, "commit", "-q", "-m", "make")
    git(remote.work, "push", "-q", "-f", str(remote.bare), BASE)


async def test_rerun_tests_the_fix_on_todays_code(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    url = f"/v1/repairs/{run.repair.id}"
    monkeypatch.setenv("SELFREPAIR_SECRET_KEY", "worker-secret")
    push_makefile(remote, 'test -f tests/test_health.py && echo "key=$$SELFREPAIR_SECRET_KEY" && false')
    assert (await console.http.post(f"{url}/rerun-validation")).status_code == 202
    assert console.jobs == [("rerun_validation", str(run.repair.id))]
    assert await rerun_validation(run.ctx, str(run.repair.id)) == "done"
    body = (await console.http.get(url)).json()
    assert (body["state"], body["last_action"]["message"]) == ("failed", "tests failed")
    assert "Rerun validation" in body["blockers"]["publish_pr"]
    result = (await console.http.get(f"{url}/diff")).json()["sandbox_result"]
    # The fix was in place, and the tests did not get the worker's secrets.
    assert result["stdout_tail"].splitlines()[-1] == "key="
    assert (await bell(console))[-1] == "Validation failed: app"

    push_makefile(remote, "true")
    assert (await console.http.post(f"{url}/rerun-validation")).status_code == 202
    assert await rerun_validation(run.ctx, str(run.repair.id)) == "done"
    assert (await console.http.get(url)).json()["state"] == "validated"


async def test_rerun_says_when_the_fix_no_longer_applies(console, monkeypatch, remote):
    run = await waiting_fix(console, monkeypatch, remote)
    (remote.work / "tests").mkdir()
    (remote.work / "tests" / "test_health.py").write_text("mine\n")
    push_makefile(remote, "true")
    await console.http.post(f"/v1/repairs/{run.repair.id}/rerun-validation")
    assert await rerun_validation(run.ctx, str(run.repair.id)) == "failed"
    repair = await reload(console, Repair, run.repair.id)
    assert "no longer applies" in repair.last_action["message"]
    assert repair.state == "validated"


# ------------------------------- pull requests -------------------------------


def test_gitlab_gets_a_draft_merge_request():
    seen = []

    def gitlab(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(201, json={"web_url": "https://gitlab.com/g/a/-/merge_requests/1"})

    url = pull_requests.open_draft(
        "gitlab", "g/a", "t", head="h", base="main", title="fix: x", body="b",
        transport=httpx.MockTransport(gitlab),
    )
    assert url.endswith("/merge_requests/1")
    assert b'"Draft: fix: x"' in seen[-1].content
    assert "/projects/g%2Fa/" in str(seen[-1].url)


def test_the_base_branch_is_never_pushed(tmp_path):
    with pytest.raises(pull_requests.PublishError, match="base branch"):
        publisher.publish_repair(
            workspace=tmp_path, patch=None, plan=None, finding=None, provider="github",
            full_name="a/b", token="t", push_env={}, branch_name="main", base_branch="main",
        )


# ------------------------------ issue comments ------------------------------


@pytest.fixture
async def issue(console):
    async with console.sessions() as s:
        repo = Repo(org_id=console.org, provider="github", full_name="acme/app",
                    default_branch=BASE)
        s.add(repo)
        await s.flush()
        row = ExternalIssue(
            org_id=console.org, repo_id=repo.id, provider="github", provider_issue_id="9001",
            number=42, title="Broken", state="open", html_url="https://github.com/acme/app/42",
            fingerprint="f" * 32,
        )
        s.add(row)
        await s.commit()
    return row


def fake_client(monkeypatch, result):
    posted = []

    class Client:
        def __init__(self, *, token):
            self.token = token

        async def comment(self, *args):
            posted.append((self.token, *args))
            if isinstance(result, Exception):
                raise result
            return result

        async def aclose(self):
            pass

    monkeypatch.setitem(comments.COMMENT_CLIENTS, "github", Client)
    return posted


async def queue_comment(console, issue):
    res = await console.http.post(
        f"/v1/issues/{issue.id}/comment", json={"actor": "ops", "body": "on it"}
    )
    assert res.status_code == 200, res.text
    name, action_id = console.jobs[-1]
    assert name == "post_external_issue_comment"
    return action_id


async def test_comment_is_posted_once_with_the_organizations_token(console, issue, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "server-token")
    posted = fake_client(monkeypatch, "https://github.com/acme/app/42#c1")
    await connect(console, "github")
    action_id = await queue_comment(console, issue)
    ctx = {"sessionmaker": console.sessions}
    assert await comments.post_external_issue_comment(ctx, action_id) == "completed"
    assert posted == [("gh-token", "acme/app", "42", "on it")]
    row = await reload(console, ExternalIssueAction, uuid.UUID(action_id))
    assert row.comment_url == "https://github.com/acme/app/42#c1"
    assert await comments.post_external_issue_comment(ctx, action_id) == "ignored"
    # Stopped while posting: it may be there, so it isn't sent again.
    await update(console, ExternalIssueAction, row.id, action_status="posting")
    assert await comments.post_external_issue_comment(ctx, action_id) == "failed"
    assert len(posted) == 1


async def test_a_failed_comment_is_visible(console, issue, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "server-token")
    request = httpx.Request("POST", "https://api.github.com")
    error = httpx.HTTPStatusError("x", request=request, response=httpx.Response(403))
    posted = fake_client(monkeypatch, error)
    ctx = {"sessionmaker": console.sessions}
    # No token of their own: the server's isn't borrowed.
    action_id = await queue_comment(console, issue)
    assert await comments.post_external_issue_comment(ctx, action_id) == "failed"
    assert posted == []
    await connect(console, "github")
    action_id = await queue_comment(console, issue)
    assert await comments.post_external_issue_comment(ctx, action_id) == "failed"
    row = await reload(console, ExternalIssueAction, uuid.UUID(action_id))
    assert row.payload["error"] == "github refused the comment (403)."
    assert (await bell(console))[-1] == "Comment not posted on #42"


async def test_who_can_comment(console, issue):
    url, body = f"/v1/issues/{issue.id}/comment", {"actor": "a", "body": "b"}
    console.who.user = console.viewer
    assert (await console.http.post(url, json=body)).status_code == 403
    console.who.user, console.who.org = console.stranger, console.other
    assert (await console.http.post(url, json=body)).status_code == 404
    console.who.user, console.who.org = console.reviewer, console.org
    console.app.state.queue = None
    assert (await console.http.post(url, json=body)).status_code == 503
