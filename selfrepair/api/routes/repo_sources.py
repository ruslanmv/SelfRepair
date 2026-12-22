"""Connecting and managing repositories (the console's Repos tab).

Registered before ``repos.router``: these fixed paths would otherwise be read
as a ``/{repo_id}``. Everything here that writes, or that reads the server's
folders or a provider account, needs an admin.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from selfrepair.api.access import AdminFlag, enqueue, require_role, same_origin
from selfrepair.api.deps import CtxDep, SessionDep
from selfrepair.connectors.service import (
    ConnectorError,
    encrypt,
    ensure_encryption_configured,
)
from selfrepair.inventory import sources
from selfrepair.inventory.credentials import get_connection, provider_token
from selfrepair.inventory.sources import SourceError
from selfrepair.persistence.connector_models import ServiceConnection
from selfrepair.persistence.models import JobTrigger, Repo, UserRole
from selfrepair.persistence.repositories import JobsRepository, ReposRepository
from selfrepair.persistence.repositories.audit import AuditRepository

router = APIRouter(prefix="/v1/repos", tags=["repos"])

MAX_ADD = 50
_PARALLEL_CHECKS = 6

CloudProvider = Literal["github", "gitlab", "huggingface"]


_require_admin = require_role("Only an admin can manage repositories.", UserRole.ADMIN)
read_access = [Depends(_require_admin)]
write_access = [Depends(same_origin), Depends(_require_admin)]


def _bad_request(exc: SourceError) -> HTTPException:
    return HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))


async def _names(session: SessionDep, org_id: uuid.UUID, provider: str) -> set[str]:
    """Lower-cased names of the active repositories already connected."""
    stmt = select(func.lower(Repo.full_name)).where(
        Repo.org_id == org_id, Repo.provider == provider, Repo.archived_at.is_(None)
    )
    return set((await session.execute(stmt)).scalars())


# --------------------------------- sources ---------------------------------


@router.get("/sources")
async def list_sources(
    ctx: CtxDep, session: SessionDep, admin: AdminFlag
) -> dict[str, Any]:
    providers = []
    for provider, label in sources.LABELS.items():
        row = await get_connection(session, ctx.org_id, provider)
        connected = bool(row and row.secret_enc)
        providers.append(
            {
                "id": provider,
                "label": label,
                "connected": connected,
                "account": row.detail if row and connected else None,
            }
        )
    return {
        "can_manage": admin,
        "providers": providers,
        "local": {"enabled": bool(sources.local_roots())},
    }


class TokenBody(BaseModel):
    token: str = Field(min_length=1, max_length=4096)


@router.put("/sources/{provider}", dependencies=write_access)
async def connect_account(
    provider: CloudProvider, body: TokenBody, ctx: CtxDep, session: SessionDep
) -> dict[str, Any]:
    """Verify an access token with the provider, then store it encrypted."""
    token = body.token.strip()
    if not token.isascii() or any(c.isspace() for c in token):
        raise HTTPException(400, "That doesn't look like an access token.")
    try:
        ensure_encryption_configured()
        async with sources.ProviderClient(provider, token) as client:
            account = await client.login()
        secret = encrypt(token)
    except ConnectorError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    except SourceError as exc:
        raise _bad_request(exc) from exc
    row = await get_connection(session, ctx.org_id, provider)
    if row is None:
        row = ServiceConnection(org_id=ctx.org_id, provider=provider)
        session.add(row)
    row.base_url = f"https://{sources.HOSTS[provider]}"
    row.secret_enc = secret
    row.status, row.detail, row.auth_method = "ok", account, "token"
    row.last_checked_at = datetime.now(UTC)
    await _audit(session, ctx, "repo.source_connect", provider)
    await session.commit()
    return {"id": provider, "connected": True, "account": account}


@router.delete("/sources/{provider}", dependencies=write_access)
async def disconnect_account(
    provider: CloudProvider, ctx: CtxDep, session: SessionDep
) -> dict[str, Any]:
    row = await get_connection(session, ctx.org_id, provider)
    if row is not None:
        await session.delete(row)
        await _audit(session, ctx, "repo.source_disconnect", provider)
        await session.commit()
    return {"id": provider, "connected": False, "account": None}


@router.get("/discover", dependencies=read_access)
async def discover(
    ctx: CtxDep,
    session: SessionDep,
    provider: CloudProvider,
    q: str = Query(default="", max_length=500),
) -> dict[str, Any]:
    """Repositories matching an account, ``owner/name`` or URL.

    With an empty query: the connected account's own repositories.
    """
    token = await provider_token(session, ctx.org_id, provider)
    try:
        kind, value = sources.parse_reference(provider, q) if q.strip() else ("owner", None)
        if kind == "repo":
            await asyncio.to_thread(sources.read_head, provider, value, token)
            found, more = [sources.RemoteRepo(full_name=str(value))], False
        else:
            async with sources.ProviderClient(provider, token) as client:
                found, more = await client.list(value)
    except SourceError as exc:
        raise _bad_request(exc) from exc
    known = await _names(session, ctx.org_id, provider)
    return {
        "kind": kind,
        "truncated": more,
        "items": [{**r.as_dict(), "added": r.full_name.lower() in known} for r in found],
    }


@router.get("/local", dependencies=read_access)
async def browse(
    ctx: CtxDep, session: SessionDep, path: str = Query(default="", max_length=1024)
) -> dict[str, Any]:
    try:
        listing = await asyncio.to_thread(sources.browse_local, path)
    except SourceError as exc:
        raise _bad_request(exc) from exc
    known = await _names(session, ctx.org_id, sources.LOCAL)
    for entry in listing["entries"]:
        entry["added"] = entry["path"].lower() in known
    listing["added"] = (listing["path"] or "").lower() in known
    return listing


# ------------------------------- add / manage -------------------------------


class AddItem(BaseModel):
    provider: Literal["github", "gitlab", "huggingface", "local"]
    full_name: str = Field(min_length=1, max_length=1024)


class AddBody(BaseModel):
    items: list[AddItem] = Field(min_length=1, max_length=MAX_ADD)
    scan: bool = True


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=write_access)
async def add_repos(
    body: AddBody, ctx: CtxDep, session: SessionDep, request: Request
) -> dict[str, Any]:
    """Connect repositories. One that can't be read doesn't block the others."""
    tokens: dict[str, str | None] = {}
    for provider in {i.provider for i in body.items} - {sources.LOCAL}:
        tokens[provider] = await provider_token(session, ctx.org_id, provider)
    limit = asyncio.Semaphore(_PARALLEL_CHECKS)

    async def check(item: AddItem) -> tuple[str, str, str]:
        if item.provider == sources.LOCAL:
            name = await asyncio.to_thread(sources.check_local, item.full_name)
        else:
            kind, name = sources.parse_reference(item.provider, item.full_name)
            if kind != "repo" or len(name) > 255:
                raise SourceError("Use the form owner/name.")
        async with limit:
            branch, sha = await asyncio.to_thread(
                sources.read_head, item.provider, name, tokens.get(item.provider)
            )
        return name, branch, sha

    checks = await asyncio.gather(*(check(i) for i in body.items), return_exceptions=True)
    repos = ReposRepository(session)
    added: dict[uuid.UUID, Repo] = {}
    failed = []
    for item, result in zip(body.items, checks, strict=True):
        if isinstance(result, SourceError):
            failed.append({"full_name": item.full_name, "error": str(result)})
        elif isinstance(result, BaseException):
            raise result
        else:
            name, branch, sha = result
            repo = await repos.connect(
                org_id=ctx.org_id, provider=item.provider, full_name=name,
                default_branch=branch, sha=sha,
            )
            added[repo.id] = repo
    jobs = []
    for repo in added.values():
        await _audit(session, ctx, "repo.connect", str(repo.id), name=repo.full_name)
        if body.scan:
            jobs.append(
                await JobsRepository(session).create(
                    org_id=ctx.org_id, repo_id=repo.id, trigger=JobTrigger.MANUAL
                )
            )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "Someone else just added one of these. Try again.") from exc
    queued = all([await enqueue(request, "process_job", str(j.id)) for j in jobs])
    return {
        "added": [
            {"id": str(r.id), "provider": r.provider, "full_name": r.full_name,
             "default_branch": r.default_branch}
            for r in added.values()
        ],
        "failed": failed,
        "scans": len(jobs),
        "queued": queued,
    }


class ManageBody(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    action: Literal["scan", "remove", "restore"]


@router.post("/manage", dependencies=write_access)
async def manage_repos(
    body: ManageBody, ctx: CtxDep, session: SessionDep, request: Request
) -> dict[str, Any]:
    """Scan, remove or restore repositories.

    Removing only archives: findings and history stay, and it can be undone.
    """
    rows = list(
        (
            await session.execute(
                select(Repo).where(Repo.org_id == ctx.org_id, Repo.id.in_(body.ids))
            )
        ).scalars()
    )
    if not rows:
        raise HTTPException(404, "repo not found")
    jobs = []
    for repo in rows:
        if body.action == "scan":
            if repo.archived_at is not None:
                continue
            jobs.append(
                await JobsRepository(session).create(
                    org_id=ctx.org_id, repo_id=repo.id, trigger=JobTrigger.MANUAL
                )
            )
        else:
            repo.archived_at = datetime.now(UTC) if body.action == "remove" else None
        await _audit(session, ctx, f"repo.{body.action}", str(repo.id), name=repo.full_name)
    await session.commit()
    queued = all([await enqueue(request, "process_job", str(j.id)) for j in jobs])
    return {"action": body.action, "count": len(jobs) or len(rows), "queued": queued}


# ---------------------------------- helpers ----------------------------------


async def _audit(
    session: SessionDep, ctx: CtxDep, action: str, target: str, name: str | None = None
) -> None:
    await AuditRepository(session).record(
        org_id=ctx.org_id,
        actor=ctx.actor or "console",
        action=action,
        target_type="repo",
        target_id=target,
        payload={"full_name": name} if name else None,
    )
