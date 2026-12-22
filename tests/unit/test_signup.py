"""Sign-up on the main API, and the admin configured in the environment."""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from selfrepair.api import main
from selfrepair.api.deps import db_session
from selfrepair.api.middleware import _match_rule
from selfrepair.api.routes import auth
from selfrepair.persistence.auth_models import UserCredential
from selfrepair.persistence.console_models import Session
from selfrepair.persistence.db import Base
from selfrepair.persistence.models import Org, User, UserRole

PASSWORD = "correct-horse"
ENV_PASSWORD = "env-admin-pass"


@pytest.fixture
async def api(tmp_path, monkeypatch):
    for name in ("ALLOW_SIGNUP", "BOOTSTRAP_EMAIL", "BOOTSTRAP_PASSWORD", "BOOTSTRAP_ORG"):
        monkeypatch.delenv(f"SELFREPAIR_{name}", raising=False)
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'db'}", poolclass=NullPool)
    tables = [m.__table__ for m in (Org, User, UserCredential, Session)]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(main, "get_app_sessionmaker", lambda: sessions)

    async def _session():
        async with sessions() as session:
            yield session

    app = FastAPI()
    app.include_router(auth.router)
    app.dependency_overrides[db_session] = _session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:

        async def post(action, email, password=PASSWORD):
            return await client.post(
                f"/v1/auth/{action}", json={"email": email, "password": password}
            )

        async def users():
            async with sessions() as session:
                return {u.email: u.role for u in (await session.execute(select(User))).scalars()}

        yield SimpleNamespace(post=post, users=users)
    await engine.dispose()


def set_env_admin(monkeypatch, password=ENV_PASSWORD):
    monkeypatch.setenv("SELFREPAIR_BOOTSTRAP_EMAIL", "boss@example.com")
    monkeypatch.setenv("SELFREPAIR_BOOTSTRAP_PASSWORD", password)


async def test_first_account_is_admin_and_later_ones_are_viewers(api):
    first = await api.post("register", "one@example.com")
    assert first.status_code == 201
    assert first.json() == {"status": "active", "email": "one@example.com", "role": "admin"}
    assert (await api.post("register", "two@example.com")).json()["role"] == "viewer"

    login = await api.post("login", "one@example.com")
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "admin"
    assert login.json()["org"]["name"] == "local"


async def test_duplicate_email_and_short_password_are_refused(api):
    await api.post("register", "one@example.com")
    assert (await api.post("register", "ONE@example.com")).status_code == 409
    assert (await api.post("register", "two@example.com", "short")).status_code == 400
    assert await api.users() == {"one@example.com": UserRole.ADMIN}


async def test_production_is_closed_unless_opted_in(api, monkeypatch):
    monkeypatch.delenv("SELFREPAIR_ENV")
    assert (await api.post("register", "one@example.com")).status_code == 403
    assert await api.users() == {}
    monkeypatch.setenv("SELFREPAIR_ALLOW_SIGNUP", "1")
    assert (await api.post("register", "one@example.com")).status_code == 201


async def test_signup_can_be_turned_off_in_development(api, monkeypatch):
    monkeypatch.setenv("SELFREPAIR_ALLOW_SIGNUP", "0")
    assert (await api.post("register", "one@example.com")).status_code == 403


async def test_startup_creates_env_admin_and_signups_are_viewers(api, monkeypatch):
    set_env_admin(monkeypatch)
    await main._setup_env_admin()
    assert (await api.post("register", "one@example.com")).json()["role"] == "viewer"
    assert (await api.post("login", "boss@example.com", ENV_PASSWORD)).status_code == 200


async def test_signup_cannot_beat_an_env_admin_missing_at_startup(api, monkeypatch):
    set_env_admin(monkeypatch)
    assert (await api.post("register", "boss@example.com")).status_code == 409
    assert (await api.post("login", "boss@example.com")).status_code == 401
    assert (await api.post("login", "boss@example.com", ENV_PASSWORD)).status_code == 200


async def test_invalid_env_admin_promotes_nobody(api, monkeypatch):
    set_env_admin(monkeypatch, password="short")
    await main._setup_env_admin()
    assert (await api.post("register", "boss@example.com")).json()["role"] == "viewer"


async def test_env_admin_takes_over_an_unverified_signup(api, monkeypatch):
    await api.post("register", "one@example.com")
    await api.post("register", "boss@example.com")
    set_env_admin(monkeypatch)
    await main._setup_env_admin()
    assert (await api.users())["boss@example.com"] == UserRole.ADMIN
    assert (await api.post("login", "boss@example.com")).status_code == 401


async def test_restart_keeps_an_existing_admins_password(api, monkeypatch):
    set_env_admin(monkeypatch)
    await main._setup_env_admin()
    set_env_admin(monkeypatch, password="another-password")
    await main._setup_env_admin()
    assert (await api.post("login", "boss@example.com", ENV_PASSWORD)).status_code == 200


async def test_startup_survives_a_database_failure(monkeypatch):
    set_env_admin(monkeypatch)

    def unavailable():
        raise OSError("database down")

    monkeypatch.setattr(main, "get_app_sessionmaker", unavailable)
    await main._setup_env_admin()


async def test_unreachable_database_is_a_clear_503(monkeypatch):
    # Port 1 refuses connections.
    monkeypatch.setenv("SELFREPAIR_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/db")
    app = FastAPI()
    app.include_router(auth.router)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/v1/auth/register", json={"email": "one@example.com", "password": PASSWORD}
        )
    assert res.status_code == 503
    assert "database" in res.json()["detail"]


def test_signup_is_rate_limited():
    assert _match_rule("POST", "/v1/auth/register").name == "auth.register"
