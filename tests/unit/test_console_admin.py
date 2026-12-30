"""The bell and the Admin pages: shapes, who may use them, and organization limits."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from selfrepair.persistence.auth_models import UserCredential
from selfrepair.persistence.console_models import Session
from selfrepair.persistence.models import AuditLog, User, UserRole
from selfrepair.persistence.repositories.notifications import NotificationsRepository


async def notify(console, org, title="Scan finished"):
    async with console.sessions() as s:
        await NotificationsRepository(s).notify(
            org_id=org, kind="report_ready", title=title, body="b",
            target_type="job", target_id="j1",
        )
        await s.commit()


async def test_bell_keeps_read_state_per_user_and_per_organization(console):
    await notify(console, console.org)
    await notify(console, console.org, "Second")
    await notify(console, console.other, "Not yours")
    body = (await console.http.get("/v1/notifications")).json()
    assert body["unread_count"] == 2
    assert [n["title"] for n in body["items"]] == ["Second", "Scan finished"]
    item = body["items"][0]
    assert item.items() >= {
        "source": "Scans", "kind": "report_ready", "link": "j1", "target_type": "job",
        "read": False,
    }.items()

    read = await console.http.post(f"/v1/notifications/{item['id']}/read")
    assert read.json() == {"ok": True, "unread_count": 1}
    assert len((await console.http.get("/v1/notifications?unread=true")).json()["items"]) == 1

    console.who.user = console.viewer
    assert (await console.http.get("/v1/notifications")).json()["unread_count"] == 2
    # Someone else's notification isn't there to be read.
    assert (await console.http.post(f"/v1/notifications/{item['id']}/read")).status_code == 404
    done = await console.http.post("/v1/notifications/read-all")
    assert done.json() == {"ok": True, "unread_count": 0}

    console.who.user = console.admin
    assert (await console.http.get("/v1/notifications")).json()["unread_count"] == 1
    console.who.user, console.who.org = console.stranger, console.other
    assert (await console.http.get("/v1/notifications")).json()["unread_count"] == 1


@pytest.mark.parametrize("path", ["stats", "users", "audit"])
async def test_admin_pages_are_for_admins(console, path):
    for user in (console.viewer, console.reviewer):
        console.who.user = user
        assert (await console.http.get(f"/v1/admin/{path}")).status_code == 403


async def test_stats_count_only_this_organization(console):
    body = (await console.http.get("/v1/admin/stats")).json()
    assert body["users"] == {"total": 3, "verified": None, "active": 3, "admins": 1}
    assert body["backends"] == {"db": "sqlite", "redis": True, "email": False}
    assert "stranger@example.com" not in str(body)


async def test_users_can_be_searched_and_opened(console):
    async with console.sessions() as s:
        s.add(Session(org_id=console.org, user_id=console.admin, token_hash="h", expires_at=datetime.now(UTC)))
        await s.commit()
    body = (await console.http.get("/v1/admin/users")).json()
    assert body["count"] == 3
    body = (await console.http.get("/v1/admin/users?query=ADMIN@")).json()
    assert [u["email"] for u in body["items"]] == ["admin@example.com"]
    assert body["items"][0]["last_login"]
    assert (await console.http.get("/v1/admin/users?query=%25")).json()["count"] == 0
    assert (await console.http.get(f"/v1/admin/users/{console.viewer}")).json()["role"] == "viewer"
    assert (await console.http.get(f"/v1/admin/users/{console.stranger}")).status_code == 404


async def test_deactivating_signs_the_user_out(console):
    async with console.sessions() as s:
        s.add(Session(org_id=console.org, user_id=console.viewer, token_hash="h", expires_at=datetime.now(UTC)))
        await s.commit()
    url = f"/v1/admin/users/{console.viewer}"
    body = (await console.http.patch(url, json={"is_active": False})).json()
    assert body["is_active"] is False
    async with console.sessions() as s:
        assert (await s.get(User, console.viewer)).disabled_at is not None
        assert (await s.execute(select(Session.revoked_at))).scalar_one() is not None
    assert (await console.http.patch(url, json={"is_active": True})).json()["is_active"] is True


async def test_a_deactivated_admin_loses_access(console):
    async with console.sessions() as s:
        (await s.get(User, console.admin)).disabled_at = datetime.now(UTC)
        await s.commit()
    assert (await console.http.get("/v1/admin/users")).status_code == 403


async def test_admins_cannot_lock_everyone_out(console, monkeypatch):
    me = f"/v1/admin/users/{console.admin}"
    for res in (
        await console.http.patch(me, json={"role": "viewer"}),
        await console.http.patch(me, json={"is_active": False}),
        await console.http.delete(me),
    ):
        assert res.status_code == 400
        assert "your own account" in res.json()["detail"]

    viewer = f"/v1/admin/users/{console.viewer}"
    assert (await console.http.patch(viewer, json={"role": "admin"})).json()["role"] == "admin"
    monkeypatch.setenv("SELFREPAIR_BOOTSTRAP_EMAIL", "Viewer@example.com")
    monkeypatch.setenv("SELFREPAIR_BOOTSTRAP_PASSWORD", "unused-here")
    res = await console.http.delete(viewer)
    assert res.status_code == 400
    assert "environment" in res.json()["detail"]


async def test_delete_and_role_changes_are_recorded(console):
    reviewer = f"/v1/admin/users/{console.reviewer}"
    assert (await console.http.patch(reviewer, json={"role": "user"})).json()["role"] == "viewer"
    assert (await console.http.delete(reviewer)).json()["status"] == "deleted"
    assert (await console.http.get(reviewer)).status_code == 404
    assert (await console.http.delete(f"/v1/admin/users/{console.stranger}")).status_code == 404
    log = (await console.http.get("/v1/admin/audit?query=admin.user")).json()
    assert [r["action"] for r in log["items"]] == ["admin.user_delete", "admin.user_update"]
    assert log["items"][0]["actor"] == "admin@example.com"


async def test_password_reset_says_there_is_no_email(console):
    res = await console.http.post(f"/v1/admin/users/{console.viewer}/send-reset")
    assert res.status_code == 409
    assert "can't send email" in res.json()["detail"]


async def test_writes_from_another_site_are_refused(console):
    res = await console.http.delete(
        f"/v1/admin/users/{console.viewer}",
        headers={"sec-fetch-site": "cross-site", "origin": "https://evil.example"},
    )
    assert res.status_code == 403


async def test_audit_hides_secrets_and_other_organizations(console):
    async with console.sessions() as s:
        for org, actor in ((console.org, str(console.admin)), (console.other, "x")):
            s.add(AuditLog(
                org_id=org, actor=actor, action="repo.connect", target_type="repo",
                target_id="1", payload={"name": "app", "nested": [{"api_token": "s3cret"}]},
            ))
        await s.commit()
    res = await console.http.get("/v1/admin/audit?actor=admin@")
    body = res.json()
    assert body["count"] == 1
    assert "app" in body["items"][0]["details"]
    assert "s3cret" not in res.text
    assert (await console.http.get("/v1/admin/audit?query=repo_connect")).json()["count"] == 0


async def test_login_refuses_a_deactivated_account(console):
    from selfrepair.auth.passwords import hash_password

    async with console.sessions() as s:
        user = await s.get(User, console.viewer)
        s.add(UserCredential(user_id=user.id, password_hash=hash_password("Test-pass-123")))
        user.disabled_at = datetime.now(UTC)
        await s.commit()
    login = {"email": "viewer@example.com", "password": "wrong-password"}
    assert (await console.http.post("/v1/auth/login", json=login)).status_code == 401
    login["password"] = "Test-pass-123"
    res = await console.http.post("/v1/auth/login", json=login)
    assert res.status_code == 403
    assert "deactivated" in res.json()["detail"]


def test_roles_are_what_the_screen_offers():
    assert [r.value for r in UserRole] == ["admin", "reviewer", "viewer"]
