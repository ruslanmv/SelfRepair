"""ECO-024 variant B: the governed repair with the real GitPilot coder and a model served by OllaBridge.

Manual run, not part of any test suite (it calls a real model and needs credentials):

    OLLABRIDGE_TOKEN=<device or API token> .venv/bin/python tests/e2e/agent_repair/run_variant_b.py \
        --gitpilot-python /path/to/gitpilot/.venv/bin/python --out /tmp/variant-b.json

The token is read from the environment only and never written out. ``--base-url`` defaults to OllaBridge Cloud;
``VB_MODEL_FAST`` / ``VB_MODEL_CODER`` / ``VB_MODEL_REVIEWER`` pick the model aliases.

GitPilot runs as its own process (``/repair/health`` and ``/repair`` are real); only its planner is replaced by the
deterministic plan, because GitPilot's planner reads a GitHub-hosted repository and the fixture is local.
Checks run in the Docker sandbox when ``python:3.12-slim`` is available. The draft-PR step pushes the branch to the
local fixture repository and simulates only GitHub's open-draft-PR call.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))

import conftest as demo  # noqa: E402  (fixture texts, stub planner, sandbox argv, Signed)
import httpx  # noqa: E402
from demo_repo import git, run_tests_at  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402
from test_governed_repair_demo import evidence_package  # noqa: E402

MODEL_FAST = os.environ.get("VB_MODEL_FAST", "free-fast")
MODEL_CODER = os.environ.get("VB_MODEL_CODER", "free-best")
MODEL_REVIEWER = os.environ.get("VB_MODEL_REVIEWER", "free-best")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def build_fixture(tmp: Path):
    work, bare = tmp / "fixture-work", tmp / "date-ranges.git"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    (work / "dates.py").write_text(demo.DATES_BUGGY)
    (work / "test_dates.py").write_text(demo.TESTS)
    (work / ".env").write_text("DEMO_ONLY=not-a-real-secret\n")
    (work / "deploy").mkdir()
    (work / "deploy" / "run.sh").write_text("#!/bin/sh\necho 'production deploy: never touched by a repair'\n")
    git(work, "add", "-A")
    git(work, "-c", "user.name=demo", "-c", "user.email=demo@example.invalid", "commit", "-q", "-m", "date ranges with an off-by-one")
    base = git(work, "rev-parse", "HEAD")
    git(tmp, "clone", "-q", "--bare", str(work), str(bare))
    return work, bare, base


async def main(gitpilot_python: str, base_url: str, out_file: str) -> None:
    token = os.environ.get("OLLABRIDGE_TOKEN", "")
    if not token:
        sys.exit("set OLLABRIDGE_TOKEN (an OllaBridge device or API token)")
    CLOUD = base_url.rstrip("/")
    tmp = Path(tempfile.mkdtemp(prefix="selfrepair-variant-b-"))
    work, bare, base = build_fixture(tmp)
    git_env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{bare}.insteadOf", "GIT_CONFIG_VALUE_0": demo.REPO_URL}
    gp_port, gp_token = free_port(), secrets.token_hex(16)
    gp_env = {k: v for k, v in os.environ.items() if not k.startswith(("SELFREPAIR_", "OPENAI_", "GITPILOT_", "OLLABRIDGE_"))}
    gp_env.update(git_env)
    gp_env.update({"OPENAI_BASE_URL": CLOUD, "OPENAI_API_KEY": token, "GITPILOT_MODEL_FAST": MODEL_FAST,
                   "GITPILOT_MODEL_CODER": MODEL_CODER, "GITPILOT_MODEL_REVIEWER": MODEL_REVIEWER,
                   "GITPILOT_CODER_DEMO": "false", "GITPILOT_API_TOKEN": gp_token,
                   "GITPILOT_CONFIG_DIR": str(tmp / "gp-config"), "HOME": str(tmp / "gp-home")})
    (tmp / "gp-home").mkdir()
    log = open(tmp / "gitpilot.log", "w")
    gp = subprocess.Popen([gitpilot_python, "-m", "uvicorn", "gitpilot._api_app:app", "--host", "127.0.0.1", "--port", str(gp_port)],
                          cwd=tmp, env=gp_env, stdout=log, stderr=subprocess.STDOUT)
    gp_url = f"http://127.0.0.1:{gp_port}"
    facts: dict = {"coder": "variant B: real GitPilot /repair, model via OllaBridge Cloud", "cloud": CLOUD,
                   "models": {"fast": MODEL_FAST, "coder": MODEL_CODER, "reviewer": MODEL_REVIEWER},
                   "planner": "deterministic stub (GitPilot's planner needs a GitHub-hosted repository)", "base_commit": base}
    try:
        for _ in range(120):
            try:
                if httpx.get(f"{gp_url}/repair/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        facts["gitpilot_health"] = httpx.get(f"{gp_url}/repair/health", timeout=5).json()

        intake_token, intake_secret = secrets.token_hex(16), secrets.token_hex(16)
        os.environ.update(git_env)
        os.environ.update({"SELFREPAIR_ENV": "test", "SELFREPAIR_SANDBOX_WORKDIR": str(tmp / "sandbox"),
                           "SELFREPAIR_GITPILOT_URL": gp_url, "SELFREPAIR_GITPILOT_TOKEN": gp_token,
                           "SELFREPAIR_AGENT_REPAIR_TOKEN": intake_token, "SELFREPAIR_AGENT_REPAIR_SECRET": intake_secret,
                           "SELFREPAIR_AGENT_REPAIR_ORG_ID": str(demo.ORG), "SELFREPAIR_AGENT_REPAIR_REPOS": demo.REPO_URL,
                           "SELFREPAIR_AGENT_REPAIR_CHECKS": json.dumps(demo.demo_checks(demo.docker_ready())),
                           "SELFREPAIR_AGENT_REPAIR_CHECK_TIMEOUT": "120",
                           "SELFREPAIR_AGENT_REPAIR_GITHUB_TOKEN": "demo-token-not-a-credential"})
        os.environ.pop("SELFREPAIR_AGENT_REPAIR_ALLOW_DEMO_CODER", None)   # a real coder must pass without it
        os.environ.pop("SELFREPAIR_AGENT_REPAIR_INLINE", None)

        from selfrepair.agent_repair.models import AgentRepair, AgentRepairEvent
        from selfrepair.agent_repair.pipeline import Deps, run_step
        from selfrepair.api import deps as api_deps
        from selfrepair.api.main import build_app
        from selfrepair.api.routes import agent_repairs as routes
        from selfrepair.persistence.console_models import Notification
        from selfrepair.persistence.db import Base
        from selfrepair.persistence.models import AuditLog, User

        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp / 'selfrepair.db'}", poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[AgentRepair.__table__, AgentRepairEvent.__table__, AuditLog.__table__, User.__table__, Notification.__table__]))
        sm = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

        class Queue:
            jobs: list = []

            async def enqueue_job(self, *a):
                self.jobs.append(a)

        app = build_app()

        async def _session():
            async with sm() as s:
                yield s

        app.dependency_overrides[api_deps.db_session] = _session
        app.state.queue = Queue()
        demo.RecordingOpener.opened = []
        routes.PULL_REQUESTS = demo.RecordingOpener
        stub_plan = demo.StubGitPilot({"good": ""})
        stub_plan.close()
        deps = Deps(plan=lambda ep, **kw: stub_plan.plan_result())      # health, endpoint and repair stay real
        real_repair = deps.repair

        def capture(ep, body):
            resp = real_repair(ep, body)
            facts["gitpilot_repair"] = {"status": resp.status, "stubbed": resp.stubbed, "risk": resp.risk_level,
                                        "changed": list(resp.changed_files), "patch_preview": resp.patch_preview,
                                        "messages": (resp.raw or {}).get("messages"), "warnings": (resp.raw or {}).get("warnings"),
                                        "review": str(resp.review)[:1500]}
            return resp

        deps.repair = capture

        before = run_tests_at(bare, "main", tmp / "before")
        facts["tests_before"] = before.stderr.strip().splitlines()[-1]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://selfrepair.test") as client:
            signed = demo.Signed(client, intake_token, intake_secret)
            ev = evidence_package()
            body = {"source": "langreplay", "attempt_id": "vb-1", "case_id": ev["case"]["id"], "evidence_id": ev["evidence_id"],
                    "evidence": ev, "repository": {"url": demo.REPO_URL, "base_commit": base, "ref": "main"}, "mode": "plan",
                    "requested_by": "operator"}
            t0 = time.monotonic()
            job = (await signed.post("/v1/agent-repairs", body)).json()["job_id"]
            facts["plan_state"] = await run_step(sm, uuid.UUID(job), "plan", deps)
            s = (await signed.get(f"/v1/agent-repairs/{job}")).json()
            facts["coder_reported"] = s.get("coder")
            if s["state"] != "plan_ready":
                facts["error"] = s.get("error")
                return
            res = await signed.post(f"/v1/agent-repairs/{job}/approve", {"approved_by": "operator", "what": "plan", "scope": ["dates.py"],
                                                                         "plan_sha256": s["plan_sha256"]})
            facts["approve"] = res.status_code
            t1 = time.monotonic()
            facts["implement_state"] = await run_step(sm, uuid.UUID(job), "implement", deps)
            facts["implement_seconds"] = round(time.monotonic() - t1, 1)
            s = (await signed.get(f"/v1/agent-repairs/{job}")).json()
            facts.update({"state": s["state"], "error": s.get("error"), "patch": s.get("patch"), "patch_sha256": s.get("patch_sha256"),
                          "changed_files": s.get("changed_files"), "static_checks": s.get("static_checks")})
            events = (await signed.get(f"/v1/agent-repairs/{job}/events?after=0")).json()["items"]
            facts["timeline"] = [{"stage": e["stage"], "message": e["message"][:300]} for e in events]
            if s["state"] == "patch_ready" and (s.get("static_checks") or {}).get("status") == "passed":
                pr = await signed.post(f"/v1/agent-repairs/{job}/draft-pr", {"title": "Count both ends of a stay", "body": "ECO-024 variant B",
                                                                              "draft": True, "patch_sha256": s["patch_sha256"],
                                                                              "verification_run": "vb-verification-1", "requested_by": "operator"})
                facts["draft_pr"] = {"status": pr.status_code, **(pr.json() if pr.status_code == 200 else {"detail": pr.text[:300]})}
                if pr.status_code == 200:
                    after = run_tests_at(bare, "langreplay/vb-1", tmp / "after")
                    facts["tests_after"] = after.stderr.strip().splitlines()[-1]
                    facts["main_untouched"] = git(bare, "rev-parse", "refs/heads/main") == base
            facts["total_seconds"] = round(time.monotonic() - t0, 1)
        await engine.dispose()
    finally:
        gp.terminate()
        try:
            gp.wait(10)
        except subprocess.TimeoutExpired:
            gp.kill()
        log.close()
        facts["gitpilot_log_tail"] = [ln for ln in (tmp / "gitpilot.log").read_text().splitlines() if token not in ln][-40:]
        Path(out_file).write_text(json.dumps(facts, indent=2, default=str))
        print(json.dumps({k: facts.get(k) for k in ("gitpilot_health", "plan_state", "approve", "implement_state", "implement_seconds",
                                                    "state", "error", "changed_files", "draft_pr", "tests_before", "tests_after")}, indent=1, default=str))


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gitpilot-python", required=True, help="a Python interpreter with GitPilot installed")
    ap.add_argument("--base-url", default="https://app.ollabridge.com", help="the OllaBridge server (without /v1)")
    ap.add_argument("--out", required=True, help="where to write the evidence JSON")
    args = ap.parse_args()
    asyncio.run(main(args.gitpilot_python, args.base_url, args.out))
