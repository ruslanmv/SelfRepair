"""`/v1/inbox` — requests other systems sent to SelfRepair.

On this API those are agent repairs (`POST /v1/agent-repairs`). The Hugging
Face Space serves the same shape from its own message table.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from selfrepair.agent_repair.models import AgentRepair
from selfrepair.api.deps import CtxDep, SessionDep

router = APIRouter(prefix="/v1/inbox", tags=["inbox"])


@router.get("")
async def list_inbox(
    ctx: CtxDep, session: SessionDep, limit: int = Query(default=200, ge=1, le=500)
) -> dict[str, Any]:
    mine = AgentRepair.org_id == ctx.org_id
    rows = (
        await session.execute(
            select(AgentRepair)
            .where(mine)
            .order_by(AgentRepair.created_at.desc())
            .limit(limit)
        )
    ).scalars()
    total = (
        await session.execute(select(func.count()).select_from(AgentRepair).where(mine))
    ).scalar_one()
    items = [
        {
            "id": str(r.id),
            "client_id": r.source,
            "requested_by": r.requested_by,
            "type": "agent_repair",
            "repo_url": r.repo_url,
            "branch": r.ref,
            "mode": "repair",
            "status": r.state,
            "job_id": None,
            "health_score": None,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
    return {"items": items, "count": total}
