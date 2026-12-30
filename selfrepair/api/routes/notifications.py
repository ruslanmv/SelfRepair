"""`/v1/notifications` — the console's bell."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from selfrepair.api.deps import CtxDep, SessionDep
from selfrepair.persistence.repositories.notifications import NotificationsRepository

router = APIRouter(prefix="/v1/notifications", tags=["notifications"])

_SOURCES = {
    "job": "Scans",
    "repair": "Repairs",
    "agent_repair": "Inbox",
    "external_issue": "Issues",
}


@router.get("")
async def list_notifications(
    ctx: CtxDep,
    session: SessionDep,
    unread: bool = False,
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, Any]:
    repo = NotificationsRepository(session)
    rows = await repo.list(ctx.org_id, ctx.user_id, unread=unread, limit=limit)
    return {
        "items": [
            {
                "id": str(n.id),
                "source": _SOURCES.get(n.target_type or "", "SelfRepair"),
                "kind": n.kind,
                "title": n.title,
                "body": n.body,
                "link": n.target_id,
                "target_type": n.target_type,
                "read": n.read_at is not None,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ],
        "unread_count": await repo.unread_count(ctx.org_id, ctx.user_id),
    }


@router.post("/read-all")
async def read_all(ctx: CtxDep, session: SessionDep) -> dict[str, Any]:
    await NotificationsRepository(session).mark_read(ctx.org_id, ctx.user_id)
    await session.commit()
    return {"ok": True, "unread_count": 0}


@router.post("/{notification_id}/read")
async def read_one(notification_id: int, ctx: CtxDep, session: SessionDep) -> dict[str, Any]:
    repo = NotificationsRepository(session)
    if not await repo.mark_read(ctx.org_id, ctx.user_id, notification_id):
        raise HTTPException(404, "Notification not found")
    await session.commit()
    return {"ok": True, "unread_count": await repo.unread_count(ctx.org_id, ctx.user_id)}
