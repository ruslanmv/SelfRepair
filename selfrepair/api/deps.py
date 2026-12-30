"""Shared FastAPI dependencies for the SelfRepair `/v1` API.

`CtxDep` is the single source of truth for tenant scope. It prefers
the values the auth middleware (M11/M12) writes onto `request.state`,
and falls back to an `X-SelfRepair-Org-Id` header (dev only) or the
`SELFREPAIR_DEV_ORG_ID` env var. Routes never read tenancy from query
parameters or request bodies.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from selfrepair.persistence import get_sessionmaker
from selfrepair.runtime_mode import is_dev_mode

logger = logging.getLogger(__name__)

_DEFAULT_DATABASE_URL = (
    "postgresql+asyncpg://selfrepair:selfrepair@localhost/selfrepair"
)
_DEFAULT_DEV_ORG_ID = "00000000-0000-0000-0000-000000000001"


def get_database_url() -> str:
    return os.getenv("SELFREPAIR_DATABASE_URL", _DEFAULT_DATABASE_URL)


def get_app_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return get_sessionmaker(get_database_url())


async def db_session() -> AsyncIterator[AsyncSession]:
    sessionmaker = get_app_sessionmaker()
    try:
        async with sessionmaker() as session:
            yield session
    except (OperationalError, OSError) as exc:
        # Refused connection, unknown host, or rejected credentials.
        logger.exception("database unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The server can't reach its database. Try again later, or ask "
                "an administrator to check it."
            ),
        ) from exc


SessionDep = Annotated[AsyncSession, Depends(db_session)]


# ----------------------------- request context -----------------------------


@dataclass(frozen=True)
class RequestContext:
    org_id: uuid.UUID
    user_id: uuid.UUID | None
    actor: str | None


def _resolve_org(
    request: Request,
    x_selfrepair_org_id: str | None = Header(default=None, alias="X-SelfRepair-Org-Id"),
) -> uuid.UUID:
    # 1. Authenticated session takes precedence.
    session_org_id = getattr(request.state, "session_org_id", None)
    if session_org_id is not None:
        return session_org_id
    # 2. Production: no session means no tenant. Fail closed.
    if not is_dev_mode():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
        )
    # 3. Development escape hatch via header / env / default dev org.
    raw = (
        x_selfrepair_org_id
        or os.getenv("SELFREPAIR_DEV_ORG_ID")
        or _DEFAULT_DEV_ORG_ID
    )
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid org_id",
        ) from exc


def request_context(
    request: Request,
    org_id: uuid.UUID = Depends(_resolve_org),
    x_selfrepair_actor: str | None = Header(default=None, alias="X-SelfRepair-Actor"),
) -> RequestContext:
    user_id = getattr(request.state, "session_user_id", None)
    # The actor header is a development convenience; in production the audit
    # actor is always the authenticated session user and cannot be spoofed.
    if is_dev_mode() and x_selfrepair_actor:
        actor: str | None = x_selfrepair_actor
    else:
        actor = str(user_id) if user_id else None
    return RequestContext(org_id=org_id, user_id=user_id, actor=actor)


CtxDep = Annotated[RequestContext, Depends(request_context)]


# ------------------------------- pagination --------------------------------


MAX_LIMIT = 500
DEFAULT_LIMIT = 50


@dataclass(frozen=True)
class Pagination:
    limit: int
    cursor: dict[str, Any] | None


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode_cursor(token: str) -> dict[str, Any]:
    try:
        padding = b"=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(token.encode("ascii") + padding)
        decoded = json.loads(raw.decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="invalid cursor") from exc
    if not isinstance(decoded, dict):
        raise HTTPException(status_code=400, detail="invalid cursor")
    return decoded


def pagination(
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> Pagination:
    if limit < 1 or limit > MAX_LIMIT:
        raise HTTPException(
            status_code=400, detail=f"limit must be between 1 and {MAX_LIMIT}"
        )
    return Pagination(
        limit=limit,
        cursor=decode_cursor(cursor) if cursor else None,
    )


PageDep = Annotated[Pagination, Depends(pagination)]


__all__ = [
    "CtxDep",
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "Pagination",
    "PageDep",
    "RequestContext",
    "SessionDep",
    "db_session",
    "decode_cursor",
    "encode_cursor",
    "get_app_sessionmaker",
    "get_database_url",
    "request_context",
]
