"""A console API on a throwaway SQLite database, with a signed-in user."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import BigInteger
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import NullPool
from starlette.middleware import Middleware


@pytest.fixture
async def console(tmp_path):
    # Imported here so tests that don't use it stay light.
    from selfrepair.agent_repair.models import AgentRepair
    from selfrepair.api.deps import db_session
    from selfrepair.api.main import build_app
    from selfrepair.api.routes import issues as issues_route
    from selfrepair.persistence import ai_review_models as ai, models as m
    from selfrepair.persistence.auth_models import UserCredential
    from selfrepair.persistence.connector_models import ServiceConnection
    from selfrepair.persistence.console_models import Notification, Session
    from selfrepair.persistence.db import Base

    compiles(JSONB, "sqlite")(lambda *_a, **_kw: "JSON")
    compiles(BigInteger, "sqlite")(lambda *_a, **_kw: "INTEGER")
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'db'}", poolclass=NullPool)
    tables = (
        m.Org, m.User, m.Repo, m.Job, m.JobEvent, m.Finding, m.Repair, m.PolicyDecision,
        m.AuditLog, m.ExternalIssue, m.ExternalIssueAction, m.Provenance,
        ServiceConnection, Notification, Session, UserCredential, AgentRepair,
        ai.AIReviewRequest, ai.AIReview, ai.AIReviewFinding, ai.AIReviewUserState,
        ai.AIReviewSettingsRow,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables])
        )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    # Letters on purpose: SQLite would turn an all-digit id into a number.
    org, other, admin, viewer, reviewer, stranger = (
        uuid.UUID(f"{c}1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d") for c in "abcdef"
    )
    async with sessions() as s:
        s.add_all([m.Org(id=org, name="acme"), m.Org(id=other, name="other")])
        await s.flush()
        for uid, oid, email, role in (
            (admin, org, "admin@example.com", m.UserRole.ADMIN),
            (viewer, org, "viewer@example.com", m.UserRole.VIEWER),
            (reviewer, org, "reviewer@example.com", m.UserRole.REVIEWER),
            (stranger, other, "stranger@example.com", m.UserRole.ADMIN),
        ):
            s.add(m.User(id=uid, org_id=oid, email=email, role=role))
        await s.commit()

    async def _session():
        async with sessions() as session:
            yield session

    jobs: list[tuple] = []

    async def enqueue_job(*args, **_kw):
        jobs.append(args)

    who = SimpleNamespace(user=admin, org=org)
    app = build_app()
    app.state.queue = SimpleNamespace(enqueue_job=enqueue_job)
    app.dependency_overrides[db_session] = _session
    app.dependency_overrides[issues_route._session] = _session

    # Innermost: runs after the real session middleware, which finds no cookie.
    class Login:
        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            state = scope.setdefault("state", {})
            state["session_user_id"], state["session_org_id"] = who.user, who.org
            await self.inner(scope, receive, send)

    app.user_middleware.append(Middleware(Login))
    transport = httpx.ASGITransport(app=app)
    headers = {"sec-fetch-site": "same-origin"}
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers=headers
    ) as client:
        yield SimpleNamespace(
            http=client, sessions=sessions, jobs=jobs, who=who, app=app, org=org, other=other,
            admin=admin, viewer=viewer, reviewer=reviewer, stranger=stranger,
        )
    await engine.dispose()
