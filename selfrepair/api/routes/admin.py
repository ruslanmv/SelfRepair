"""`/v1/admin` — users, system status and the audit trail, for admins.

Everything is limited to the admin's own organization. The account named by
``SELFREPAIR_BOOTSTRAP_EMAIL`` is the root admin: it would come back on the next
start, so it can't be demoted, deactivated or deleted here.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select, update

from selfrepair.agent_repair.models import AgentRepair
from selfrepair.api.access import require_role, same_origin
from selfrepair.api.deps import CtxDep, SessionDep
from selfrepair.auth.accounts import is_env_admin, lock_accounts
from selfrepair.persistence.console_models import Session
from selfrepair.persistence.models import AuditLog, Job, User, UserRole
from selfrepair.persistence.repositories.audit import AuditRepository
from selfrepair.persistence.repositories.notifications import NotificationsRepository

router = APIRouter(
    prefix="/v1/admin",
    tags=["admin"],
    dependencies=[Depends(require_role("Only an admin can do this.", UserRole.ADMIN))],
)
write_access = [Depends(same_origin)]

_SECRET_KEY = re.compile(r"token|secret|password|credential|api_?key", re.IGNORECASE)


def _user_view(user: User, last_login: datetime | None = None) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "email": user.email,
        "username": None,  # accounts are email-only on this server
        "display_name": None,
        "role": user.role.value,
        "roles": [r.value for r in UserRole],
        "is_active": user.disabled_at is None,
        "email_verified": None,  # this server doesn't verify emails...
        "can_reset": False,  # ...or send any
        "is_root": is_env_admin(user),
        "created_at": user.created_at.isoformat(),
        "last_login": last_login.isoformat() if last_login else None,
    }


async def _last_logins(session: SessionDep, ids: list[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    stmt = (
        select(Session.user_id, func.max(Session.created_at))
        .where(Session.user_id.in_(ids))
        .group_by(Session.user_id)
    )
    return {user_id: at for user_id, at in (await session.execute(stmt)).all()}


async def _get_user(session: SessionDep, ctx: CtxDep, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None or user.org_id != ctx.org_id:
        raise HTTPException(404, "User not found")
    return user


async def _count(session: SessionDep, *where: Any) -> int:
    stmt = select(func.count()).where(*where)
    return (await session.execute(stmt)).scalar_one()


@router.get("/stats")
async def stats(ctx: CtxDep, session: SessionDep, request: Request) -> dict[str, Any]:
    mine = User.org_id == ctx.org_id
    recent = (
        await session.execute(
            select(User).where(mine).order_by(User.created_at.desc()).limit(5)
        )
    ).scalars()
    return {
        "users": {
            "total": await _count(session, mine),
            "verified": None,
            "active": await _count(session, mine, User.disabled_at.is_(None)),
            "admins": await _count(session, mine, User.role == UserRole.ADMIN),
        },
        "messages": await _count(session, AgentRepair.org_id == ctx.org_id),
        "jobs": await _count(session, Job.org_id == ctx.org_id),
        "notifications_unread": await NotificationsRepository(session).unread_count(
            ctx.org_id, ctx.user_id
        ),
        "backends": {
            "db": session.get_bind().dialect.name,
            "redis": getattr(request.app.state, "queue", None) is not None,
            "email": False,
        },
        "recent_signups": [
            {
                "id": str(u.id),
                "email": u.email,
                "username": None,
                "created_at": u.created_at.isoformat(),
            }
            for u in recent
        ],
    }


@router.get("/users")
async def list_users(
    ctx: CtxDep,
    session: SessionDep,
    query: str = Query(default="", max_length=320),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    where = [User.org_id == ctx.org_id]
    if query.strip():
        where.append(func.lower(User.email).contains(query.strip().lower(), autoescape=True))
    rows = list(
        (
            await session.execute(
                select(User)
                .where(*where)
                .order_by(User.created_at.desc(), User.id)
                .offset(offset)
                .limit(limit)
            )
        ).scalars()
    )
    logins = await _last_logins(session, [u.id for u in rows])
    return {
        "items": [_user_view(u, logins.get(u.id)) for u in rows],
        "count": await _count(session, *where),
        "limit": limit,
        "offset": offset,
    }


@router.get("/users/{user_id}")
async def get_user(user_id: uuid.UUID, ctx: CtxDep, session: SessionDep) -> dict[str, Any]:
    user = await _get_user(session, ctx, user_id)
    logins = await _last_logins(session, [user.id])
    activity = (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.org_id == ctx.org_id, AuditLog.actor == str(user.id))
            .order_by(AuditLog.id.desc())
            .limit(20)
        )
    ).scalars()
    return {
        **_user_view(user, logins.get(user.id)),
        "recent_activity": [
            {"action": a.action, "details": _details(a), "ts": a.ts.isoformat()}
            for a in activity
        ],
    }


class UserPatch(BaseModel):
    # "user" is what the console calls the lowest role.
    role: Literal["admin", "reviewer", "viewer", "user"] | None = None
    is_active: bool | None = None
    email_verified: bool | None = None


async def _guard(session: SessionDep, ctx: CtxDep, user: User, verb: str) -> None:
    """Refuse taking access away from the root, yourself, or the last admin."""
    if is_env_admin(user):
        raise HTTPException(
            400, f"This admin is set in the server's environment, so you can't {verb} it here."
        )
    if user.id == ctx.user_id:
        raise HTTPException(400, f"You can't {verb} your own account.")
    if user.role == UserRole.ADMIN and user.disabled_at is None:
        others = await _count(
            session, User.org_id == ctx.org_id, User.role == UserRole.ADMIN,
            User.disabled_at.is_(None), User.id != user.id,
        )
        if others == 0:
            raise HTTPException(400, f"You can't {verb} the last admin.")


@router.patch("/users/{user_id}", dependencies=write_access)
async def update_user(
    user_id: uuid.UUID, body: UserPatch, ctx: CtxDep, session: SessionDep
) -> dict[str, Any]:
    if body.email_verified is not None:
        raise HTTPException(400, "This server doesn't verify email addresses.")
    await lock_accounts(session)  # two admins can't demote each other at once
    user = await _get_user(session, ctx, user_id)
    changes: dict[str, Any] = {}
    if body.role is not None:
        role = UserRole.VIEWER if body.role == "user" else UserRole(body.role)
        if role != user.role:
            await _guard(session, ctx, user, "change the role of")
            changes["role"] = f"{user.role.value} -> {role.value}"
            user.role = role
    if body.is_active is not None and body.is_active != (user.disabled_at is None):
        if body.is_active:
            user.disabled_at = None
        else:
            await _guard(session, ctx, user, "deactivate")
            user.disabled_at = datetime.now(UTC)
            await session.execute(
                update(Session)
                .where(Session.user_id == user.id, Session.revoked_at.is_(None))
                .values(revoked_at=datetime.now(UTC))
                .execution_options(synchronize_session=False)
            )
        changes["is_active"] = body.is_active
    if changes:
        await _audit(session, ctx, "admin.user_update", user, changes)
    await session.commit()
    logins = await _last_logins(session, [user.id])
    return _user_view(user, logins.get(user.id))


@router.post("/users/{user_id}/send-reset", dependencies=write_access)
async def send_reset(user_id: uuid.UUID, ctx: CtxDep, session: SessionDep) -> None:
    await _get_user(session, ctx, user_id)
    raise HTTPException(409, "This server can't send email, so no reset was sent.")


@router.delete("/users/{user_id}", dependencies=write_access)
async def delete_user(user_id: uuid.UUID, ctx: CtxDep, session: SessionDep) -> dict[str, Any]:
    await lock_accounts(session)
    user = await _get_user(session, ctx, user_id)
    await _guard(session, ctx, user, "delete")
    await _audit(session, ctx, "admin.user_delete", user, {"email": user.email})
    await session.delete(user)
    await session.commit()
    return {"status": "deleted", "id": str(user_id)}


async def _audit(
    session: SessionDep, ctx: CtxDep, action: str, user: User, payload: dict[str, Any]
) -> None:
    await AuditRepository(session).record(
        org_id=ctx.org_id, actor=ctx.actor or "console", action=action,
        target_type="user", target_id=str(user.id), payload=payload,
    )


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: "***" if _SECRET_KEY.search(str(k)) else _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def _details(row: AuditLog) -> str:
    target = f"{row.target_type} {row.target_id}"
    if not row.payload:
        return target
    return f"{target} {json.dumps(_redact(row.payload), ensure_ascii=False)}"[:1000]


@router.get("/audit")
async def audit(
    ctx: CtxDep,
    session: SessionDep,
    query: str = Query(default="", max_length=64),
    actor: str = Query(default="", max_length=320),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Newest first. ``actor`` matches a user id or part of an email."""
    emails = {
        str(user_id): email
        for user_id, email in (
            await session.execute(select(User.id, User.email).where(User.org_id == ctx.org_id))
        ).all()
    }
    where = [AuditLog.org_id == ctx.org_id]
    if query.strip():
        where.append(AuditLog.action.contains(query.strip(), autoescape=True))
    if actor.strip():
        needle = actor.strip().lower()
        ids = [i for i, email in emails.items() if needle in email.lower()]
        where.append(AuditLog.actor.in_([actor.strip(), *ids]))
    rows = (
        await session.execute(
            select(AuditLog)
            .where(*where)
            .order_by(AuditLog.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars()
    return {
        "items": [
            {
                "id": r.id,
                "actor": emails.get(r.actor, r.actor),
                "action": r.action,
                "details": _details(r),
                "ts": r.ts.isoformat(),
            }
            for r in rows
        ],
        "count": await _count(session, *where),
        "limit": limit,
        "offset": offset,
    }
