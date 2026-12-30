"""Connecting repositories: references, local folders, the API, and the worker."""
from __future__ import annotations

import ast
import inspect
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import BigInteger, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import NullPool

import selfrepair.api.routes as routes_pkg
from selfrepair.agent_repair.models import AgentRepair
from selfrepair.api.deps import db_session
from selfrepair.api.main import build_app
from selfrepair.api.routes import inbox, repo_sources, repos
from selfrepair.inventory import sources
from selfrepair.inventory.sources import SourceError
from selfrepair.persistence.connector_models import ServiceConnection
from selfrepair.persistence.db import Base
from selfrepair.persistence.models import (
    AuditLog,
    Finding,
    Job,
    JobEvent,
    Org,
    Repair,
    Repo,
    User,
    UserRole,
)
from selfrepair.state.machine import JobState
from selfrepair.worker.main import WorkerSettings
from selfrepair.worker.pipeline import StageContext
from selfrepair.worker.repo_sync import sync_repo
from selfrepair.worker.stages import clone as clone_mod, publish_stage, scan as scan_mod


@compiles(JSONB, "sqlite")
def _jsonb(_type, _compiler, **_kw):
    return "JSON"


@compiles(BigInteger, "sqlite")
def _bigint(_type, _compiler, **_kw):
    return "INTEGER"


def git(repo: Path, *args: str) -> str:
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(
        ["git", "-C", str(repo), *ident, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def work(tmp_path, monkeypatch) -> Path:
    """An allowed root holding one Git project, one plain folder and a secret outside."""
    root = tmp_path / "work"
    app = root / "app"
    app.mkdir(parents=True)
    (root / "notes").mkdir()
    (tmp_path / "secret").mkdir()
    git(app, "init", "-q", "-b", "trunk")
    (app / "a.txt").write_text("one\n")
    git(app, "add", ".")
    git(app, "commit", "-q", "-m", "one")
    monkeypatch.setenv("SELFREPAIR_LOCAL_REPO_ROOTS", str(root))
    return root


@pytest.fixture
async def api(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'db'}", poolclass=NullPool)
    models = (Org, User, Repo, Job, JobEvent, Finding, Repair, AuditLog, ServiceConnection,
              AgentRepair)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(c, tables=[m.__table__ for m in models])
        )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    # Letters on purpose: SQLite would turn an all-digit id into a number.
    org, admin, viewer = (uuid.UUID(f"{c}1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d") for c in "abc")
    async with sessions() as s:
        s.add(Org(id=org, name="acme"))
        await s.flush()
        s.add(User(id=admin, org_id=org, email="a@example.com", role=UserRole.ADMIN))
        s.add(User(id=viewer, org_id=org, email="v@example.com", role=UserRole.VIEWER))
        await s.commit()

    async def _session():
        async with sessions() as session:
            yield session

    jobs: list[tuple] = []

    class Queue:
        async def enqueue_job(self, *args):
            jobs.append(args)

    who = SimpleNamespace(user=admin, org=org)
    app = FastAPI()
    app.state.queue = Queue()
    for module in (repo_sources, repos, inbox):
        app.include_router(module.router)
    app.dependency_overrides[db_session] = _session

    @app.middleware("http")
    async def _login(request, call_next):
        request.state.session_user_id, request.state.session_org_id = who.user, who.org
        return await call_next(request)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield SimpleNamespace(
            http=client, sessions=sessions, jobs=jobs, who=who, org=org, viewer=viewer, app=app
        )
    await engine.dispose()


async def add_local(api, work, **extra):
    item = {"provider": "local", "full_name": str(work / "app")}
    return await api.http.post("/v1/repos", json={"items": [item], **extra})


# ------------------------------- references -------------------------------


@pytest.mark.parametrize(
    ("provider", "text", "expected"),
    [
        ("github", "ruslanmv", ("owner", "ruslanmv")),
        ("github", "octo/app", ("repo", "octo/app")),
        ("github", "https://github.com/octo/app.git", ("repo", "octo/app")),
        ("github", "github.com/octo/app/tree/main/src?x=1", ("repo", "octo/app")),
        ("github", "git@github.com:octo/.github.git", ("repo", "octo/.github")),
        ("gitlab", "https://gitlab.com/a/b/c/-/issues", ("repo", "a/b/c")),
        ("huggingface", "https://huggingface.co/spaces/o/n/tree/main", ("repo", "spaces/o/n")),
        ("huggingface", "o/model", ("repo", "o/model")),
    ],
)
def test_reference_forms(provider, text, expected):
    assert sources.parse_reference(provider, text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "https://evil.example/octo/app", "octo/../x", "--upload-pack=x/y", "octo/a b",
     "https://github.com@evil.example/o/n"],
)
def test_unsafe_or_foreign_references_are_refused(text):
    with pytest.raises(SourceError):
        sources.parse_reference("github", text)


def test_token_never_appears_in_the_clone_url():
    url, env = sources.git_access("github", "octo/app", "s3cret")
    assert url == "https://github.com/octo/app.git"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"


async def test_account_listing_uses_the_provider_api():
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/users/octo":
            return httpx.Response(200, json={"type": "User"})
        if request.url.path == "/users/octo/repos":
            return httpx.Response(200, json=[{"full_name": "octo/app", "pushed_at": "2026"}])
        return httpx.Response(404)

    async with sources.ProviderClient("github", transport=httpx.MockTransport(answer)) as c:
        rows, more = await c.list("octo")
        assert [r.full_name for r in rows] == ["octo/app"]
        assert more is False
        with pytest.raises(SourceError, match="No GitHub account"):
            await c.list("nobody")


# ------------------------------ local folders ------------------------------


def test_browse_lists_git_projects_first(work):
    listing = sources.browse_local("")
    assert [(e["name"], e["is_repo"]) for e in listing["entries"]] == [
        ("app", True), ("notes", False),
    ]
    assert listing["parent"] is None


def test_folders_outside_the_roots_are_refused(work, tmp_path):
    (work / "link").symlink_to(tmp_path / "secret")
    for path in (tmp_path / "secret", work / "link", work / ".." / "secret", Path("/etc")):
        with pytest.raises(SourceError, match="outside"):
            sources.resolve_local(str(path))
    assert "link" not in [e["name"] for e in sources.browse_local("")["entries"]]


def test_local_folders_are_off_by_default(work, monkeypatch):
    monkeypatch.delenv("SELFREPAIR_LOCAL_REPO_ROOTS")
    with pytest.raises(SourceError, match="turned off"):
        sources.resolve_local(str(work / "app"))


# ----------------------------------- API -----------------------------------


async def test_add_local_repo_and_scan(api, work):
    res = await add_local(api, work)
    assert res.status_code == 201
    body = res.json()
    assert body["added"][0]["default_branch"] == "trunk"
    assert (body["failed"], body["scans"], body["queued"]) == ([], 1, True)
    assert api.jobs[0][0] == "process_job"
    listed = (await api.http.get("/v1/repos")).json()["items"]
    assert [r["full_name"] for r in listed] == [str(work / "app")]
    browse = (await api.http.get("/v1/repos/local")).json()
    assert browse["entries"][0]["added"] is True


async def test_a_bad_item_does_not_block_the_others(api, work):
    items = [{"provider": "local", "full_name": str(work / n)} for n in ("notes", "app")]
    body = (await api.http.post("/v1/repos", json={"items": items, "scan": False})).json()
    assert len(body["added"]) == 1
    assert "isn't a Git repository" in body["failed"][0]["error"]
    assert api.jobs == []


async def test_remove_restore_and_add_again(api, work):
    repo_id = (await add_local(api, work, scan=False)).json()["added"][0]["id"]

    async def manage(action):
        body = {"ids": [repo_id], "action": action}
        assert (await api.http.post("/v1/repos/manage", json=body)).status_code == 200
        return len((await api.http.get("/v1/repos")).json()["items"])

    assert await manage("remove") == 0
    assert await manage("restore") == 1
    assert await manage("remove") == 0
    again = (await add_local(api, work, scan=False)).json()["added"][0]["id"]
    assert again == repo_id


async def test_viewers_cannot_manage_or_browse(api, work):
    api.who.user = api.viewer
    assert (await add_local(api, work)).status_code == 403
    assert (await api.http.get("/v1/repos/local")).status_code == 403
    assert (await api.http.get("/v1/repos/sources")).json()["can_manage"] is False


async def test_other_organizations_cannot_manage_a_repo(api, work):
    repo_id = (await add_local(api, work)).json()["added"][0]["id"]
    async with api.sessions() as s:
        (await s.get(Repo, uuid.UUID(repo_id))).org_id = uuid.UUID(int=api.org.int + 1)
        await s.commit()
    body = {"ids": [repo_id], "action": "remove"}
    assert (await api.http.post("/v1/repos/manage", json=body)).status_code == 404


async def test_cross_site_requests_are_blocked(api, work):
    res = await api.http.post(
        "/v1/repos", json={"items": [{"provider": "local", "full_name": "x"}]},
        headers={"sec-fetch-site": "cross-site"},
    )
    assert res.status_code == 403


async def test_token_is_verified_encrypted_and_never_returned(api, monkeypatch):
    async def login(self):
        return "octo"

    monkeypatch.setattr(sources.ProviderClient, "login", login)
    res = await api.http.put("/v1/repos/sources/github", json={"token": "s3cret"})
    assert res.json() == {"id": "github", "connected": True, "account": "octo"}
    listed = await api.http.get("/v1/repos/sources")
    assert "s3cret" not in listed.text
    async with api.sessions() as s:
        row = (await s.execute(select(ServiceConnection))).scalar_one()
    assert "s3cret" not in row.secret_enc
    await api.http.delete("/v1/repos/sources/github")
    providers = (await api.http.get("/v1/repos/sources")).json()["providers"]
    assert not any(p["connected"] for p in providers)


async def test_inbox_lists_this_organizations_requests(api):
    assert (await api.http.get("/v1/inbox")).json() == {"items": [], "count": 0}
    async with api.sessions() as s:
        for org, case in ((api.org, "mine"), (uuid.UUID(int=api.org.int + 1), "other")):
            s.add(AgentRepair(org_id=org, attempt_id=case, case_id=case, evidence_id="e",
                              evidence={}, repo_url=f"https://x/{case}", base_commit="c"))
        await s.commit()
    body = (await api.http.get("/v1/inbox")).json()
    assert body["count"] == 1
    assert body["items"][0]["repo_url"] == "https://x/mine"


def test_app_serves_the_console_paths():
    paths = set(build_app().openapi()["paths"])
    assert {"/v1/inbox", "/v1/repos/sources", "/v1/repos/local", "/v1/repos/manage"} <= paths


# ---------------------------------- worker ----------------------------------


def test_every_job_the_api_enqueues_has_a_worker_function():
    queued = set()
    for file in Path(routes_pkg.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                index = {"enqueue_job": 0, "enqueue": 1, "_start": 0}.get(name)
                if index is not None and len(node.args) > index:
                    arg = node.args[index]
                    if isinstance(arg, ast.Constant):
                        queued.add(arg.value)
    assert queued >= {
        "process_job", "sync_repo", "publish_pr", "rerun_validation",
        "post_external_issue_comment",
    }
    handled = {f.__name__ for f in WorkerSettings.functions}
    assert queued <= handled


async def test_sync_refreshes_the_latest_commit(api, work):
    repo_id = (await add_local(api, work)).json()["added"][0]["id"]
    git(work / "app", "commit", "-q", "--allow-empty", "-m", "two")
    assert (await api.http.post("/v1/repos/sync", json={"repo_id": repo_id})).status_code == 202
    name, *args = api.jobs[-1]
    assert name == "sync_repo"
    inspect.signature(sync_repo).bind({}, *args)
    assert await sync_repo({"sessionmaker": api.sessions}, *args) == "synced 1/1"
    async with api.sessions() as s:
        repo = await s.get(Repo, uuid.UUID(repo_id))
    assert repo.last_seen_sha == git(work / "app", "rev-parse", "HEAD")


async def test_local_repo_is_cloned_but_never_written(api, work, tmp_path, monkeypatch):
    repo_id = uuid.UUID((await add_local(api, work)).json()["added"][0]["id"])
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setattr(clone_mod, "workspace_for", lambda _job: workspace)
    before = git(work / "app", "for-each-ref")
    async with api.sessions() as session:
        ctx = StageContext(job_id=uuid.uuid4(), org_id=api.org, repo_id=repo_id,
                           state=JobState.CLONING, session=session, extra={})
        assert (await clone_mod.clone_stage(ctx)).next_state == JobState.ANALYZING
        assert (workspace / "a.txt").is_file()
        assert git(workspace, "remote") == ""
        ctx.extra["applied_repairs"] = [
            {"finding_kind": "k", "files_changed": ["a.txt"], "patch": SimpleNamespace(diff="D")}
        ]
        result = await publish_stage(ctx)
    assert result.next_state == JobState.COMPLETED
    assert result.payload["fixes"][0]["diff"] == "D"
    assert git(work / "app", "for-each-ref") == before
    assert git(work / "app", "status", "--porcelain") == ""


@pytest.mark.parametrize("raises", [True, False])
async def test_a_scan_where_every_scanner_fails_is_not_clean(tmp_path, monkeypatch, raises):
    def broken(*_args, **_kw):
        if raises:
            raise OSError("no docker")
        return SimpleNamespace(
            returncode=125, stderr="", sarif_result=SimpleNamespace(findings=())
        )

    monkeypatch.setattr(scan_mod, "workspace_for", lambda _job: tmp_path)
    monkeypatch.setattr(scan_mod, "discover_scanners", lambda: [SimpleNamespace(id="semgrep")])
    monkeypatch.setattr(scan_mod, "run_scanner", broken)
    ctx = StageContext(job_id=uuid.uuid4(), org_id=uuid.uuid4(), repo_id=uuid.uuid4(),
                       state=JobState.SCANNING, session=None, extra={})
    with pytest.raises(RuntimeError, match="no scanner could run"):
        await scan_mod.scan_stage(ctx)
