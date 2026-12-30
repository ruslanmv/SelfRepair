"""Who may do what in the console: role checks and same-origin writes."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status

from selfrepair.api.deps import CtxDep, SessionDep
from selfrepair.connectors.service import ConnectorError, assert_mutation_origin
from selfrepair.persistence.models import User, UserRole
from selfrepair.runtime_mode import is_dev_mode

logger = logging.getLogger(__name__)


async def has_role(
    request: Request, ctx: CtxDep, session: SessionDep, roles: tuple[UserRole, ...]
) -> bool:
    user_id = getattr(request.state, "session_user_id", None)
    if user_id is None:
        return is_dev_mode()
    user = await session.get(User, user_id)
    return (
        user is not None
        and user.org_id == ctx.org_id
        and user.disabled_at is None
        and user.role in roles
    )


async def is_admin(request: Request, ctx: CtxDep, session: SessionDep) -> bool:
    return await has_role(request, ctx, session, (UserRole.ADMIN,))


AdminFlag = Annotated[bool, Depends(is_admin)]


def require_role(detail: str, *roles: UserRole) -> Callable[..., Awaitable[None]]:
    """Dependency answering 403 with ``detail`` unless the user has a role."""

    async def check(request: Request, ctx: CtxDep, session: SessionDep) -> None:
        if not await has_role(request, ctx, session, roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail)

    return check


def same_origin(request: Request) -> None:
    # Browsers set Sec-Fetch-Site themselves. Checking it first keeps the Vite
    # dev proxy working, where Origin and Host differ.
    if request.headers.get("sec-fetch-site") == "same-origin":
        return
    try:
        assert_mutation_origin(request.headers, host=request.headers.get("host", ""))
    except ConnectorError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


async def enqueue(request: Request, job: str, *args: Any, **options: Any) -> bool:
    """Queue a worker job; False when the queue can't be reached."""
    queue = getattr(request.app.state, "queue", None)
    if queue is None:
        return False
    try:
        await queue.enqueue_job(job, *args, **options)
    except Exception:
        logger.warning("could not enqueue %s", job, exc_info=True)
        return False
    return True
