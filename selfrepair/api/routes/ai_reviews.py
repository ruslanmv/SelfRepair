"""`/v1/ai-reviews`: private review drafts for pull and merge requests.

There is no endpoint that posts to a provider, on purpose. Every read is
limited to the caller's organization and to repositories that are still
connected. Admins and reviewers can see and edit comment drafts; viewers see
the findings.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Select, and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.ai_reviews.reader import (
    PROVIDERS,
    ReadError,
    RequestSnapshot,
    file_url,
    reader_for,
    request_url,
)
from selfrepair.ai_reviews.service import (
    ACTIVE,
    DEBOUNCE_SECONDS,
    DONE,
    JOB,
    ai_connection,
    aware,
    record,
)
from selfrepair.ai_reviews.settings import (
    save_settings,
    settings_for_repo,
    workspace_settings,
)
from selfrepair.api.access import enqueue, has_role, is_admin, require_role, same_origin
from selfrepair.api.deps import CtxDep, PageDep, SessionDep, encode_cursor
from selfrepair.connectors import ollabridge_local
from selfrepair.persistence.ai_review_models import (
    AIReview,
    AIReviewFinding,
    AIReviewRequest,
    AIReviewUserState,
)
from selfrepair.persistence.models import Repo, UserRole
from selfrepair.persistence.repositories.audit import AuditRepository
from selfrepair.reviewer.credentials import first_env

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/ai-reviews", tags=["ai-reviews"])

_EDITORS = (UserRole.ADMIN, UserRole.REVIEWER)
editor = [
    Depends(same_origin),
    Depends(require_role("Only admins and reviewers can do this.", *_EDITORS)),
]
admin = [
    Depends(same_origin),
    Depends(require_role("Only admins can change these settings.", UserRole.ADMIN)),
]


async def _can_edit(request: Request, ctx: CtxDep, session: SessionDep) -> bool:
    return await has_role(request, ctx, session, _EDITORS)


EditorFlag = Annotated[bool, Depends(_can_edit)]


def _user(ctx: CtxDep) -> uuid.UUID:
    if ctx.user_id is None:
        raise HTTPException(401, "Sign in to keep your own drafts and read marks.")
    return ctx.user_id


UserDep = Annotated[uuid.UUID, Depends(_user)]

_outdated = or_(
    AIReview.head_sha != AIReviewRequest.head_sha,
    AIReview.target_branch != AIReviewRequest.target_branch,
)
_unread = and_(
    AIReview.status.in_(DONE),
    AIReviewRequest.state == "open",
    func.coalesce(AIReviewUserState.is_read, False).is_(False),
)
_attention = and_(
    AIReviewRequest.state == "open",
    or_(
        AIReview.status == "failed",
        and_(
            AIReview.status.in_(DONE), ~_outdated,
            AIReview.critical_count + AIReview.warning_count > 0,
        ),
    ),
)


def _inbox(stmt: Select[Any], ctx: CtxDep) -> Select[Any]:
    """One row per request, with its latest review and the caller's own state."""
    return (
        stmt.select_from(AIReviewRequest)
        .join(Repo, Repo.id == AIReviewRequest.repo_id)
        .join(AIReview, AIReview.id == AIReviewRequest.latest_review_id)
        .outerjoin(
            AIReviewUserState,
            and_(
                AIReviewUserState.review_id == AIReview.id,
                AIReviewUserState.user_id == ctx.user_id,
            ),
        )
        .where(AIReviewRequest.org_id == ctx.org_id, Repo.archived_at.is_(None))
    )


# ── inbox ────────────────────────────────────────────────────────────────────


@router.get("")
async def list_reviews(
    ctx: CtxDep,
    session: SessionDep,
    page: PageDep,
    q: str = Query(default="", max_length=200),
    repo_id: uuid.UUID | None = None,
    provider: Literal["github", "gitlab"] | None = None,
    status: Literal["queued", "reviewing", "active", "complete", "partial", "failed", "skipped",
                    "cancelled", "outdated", "attention"] | None = None,
    severity: Literal["critical", "warning", "suggestion", "none"] | None = None,
    author: str = Query(default="", max_length=255),
    unread: bool = False,
    state: Literal["open", "all"] = "open",
    updated_since: datetime | None = None,
) -> dict[str, Any]:
    stmt = _inbox(select(AIReviewRequest, AIReview, Repo, AIReviewUserState), ctx)
    if state == "open":
        stmt = stmt.where(AIReviewRequest.state == "open")
    if repo_id:
        stmt = stmt.where(Repo.id == repo_id)
    if provider:
        stmt = stmt.where(Repo.provider == provider)
    if author:
        stmt = stmt.where(func.lower(AIReviewRequest.author) == author.lower())
    if updated_since:
        stmt = stmt.where(AIReviewRequest.last_activity_at >= aware(updated_since))
    if status == "outdated":
        stmt = stmt.where(_outdated)
    elif status == "attention":
        stmt = stmt.where(_attention)
    elif status:
        stmt = stmt.where(AIReview.status.in_(ACTIVE if status == "active" else (status,)))
    if severity == "none":
        stmt = stmt.where(
            AIReview.status.in_(DONE),
            AIReview.critical_count + AIReview.warning_count + AIReview.suggestion_count == 0,
        )
    elif severity:
        stmt = stmt.where(getattr(AIReview, f"{severity}_count") > 0)
    if unread:
        stmt = stmt.where(_unread)
    if text := q.strip():
        number = text.lstrip("#!")
        match = [
            AIReviewRequest.title.icontains(text, autoescape=True),
            Repo.full_name.icontains(text, autoescape=True),
            AIReviewRequest.author.icontains(text, autoescape=True),
        ]
        if number.isdigit() and len(number) < 10:
            match.append(AIReviewRequest.number == int(number))
        stmt = stmt.where(or_(*match))
    if page.cursor:
        try:
            at = datetime.fromisoformat(page.cursor["at"])
            last = uuid.UUID(page.cursor["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(400, "invalid cursor") from exc
        stmt = stmt.where(
            or_(
                AIReviewRequest.last_activity_at < at,
                and_(AIReviewRequest.last_activity_at == at, AIReviewRequest.id < last),
            )
        )
    stmt = stmt.order_by(AIReviewRequest.last_activity_at.desc(), AIReviewRequest.id.desc())
    rows = (await session.execute(stmt.limit(page.limit + 1))).all()
    more = len(rows) > page.limit
    rows = rows[: page.limit]
    cursor = None
    if more:
        req = rows[-1][0]
        cursor = encode_cursor({"at": req.last_activity_at.isoformat(), "id": str(req.id)})
    return {"items": [_item(*row) for row in rows], "next_cursor": cursor}


@router.get("/stats")
async def stats(ctx: CtxDep, session: SessionDep) -> dict[str, int]:
    def count(where: Any) -> Any:
        return func.count().filter(where)

    row = (
        await session.execute(
            _inbox(
                select(
                    count(AIReviewRequest.state == "open"), count(_unread),
                    count(and_(AIReviewRequest.state == "open", AIReview.status.in_(ACTIVE))),
                    count(_attention),
                ),
                ctx,
            )
        )
    ).one()
    return dict(zip(("all", "unread", "reviewing", "attention"), row, strict=True))


@router.post("/sync", status_code=202, dependencies=editor)
async def sync(request: Request, ctx: CtxDep) -> dict[str, bool]:
    """Look for new requests now, at most once a minute."""
    minute = datetime.now(UTC).strftime("%Y%m%d%H%M")
    queued = await enqueue(
        request, "sync_ai_reviews", str(ctx.org_id), _job_id=f"ai-sync:{ctx.org_id}:{minute}"
    )
    if not queued:
        raise HTTPException(503, "The worker queue can't be reached. Try again later.")
    return {"queued": True}


# ── settings ─────────────────────────────────────────────────────────────────


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Any] = Field(default_factory=dict)
    repositories: dict[uuid.UUID, bool] = Field(default_factory=dict, max_length=500)


@router.get("/settings")
async def get_settings(
    request: Request, ctx: CtxDep, session: SessionDep, ai: bool = False
) -> dict[str, Any]:
    """The settings. `ai=true` also asks the AI service for its models, which can be slow."""
    settings, on = await workspace_settings(session, ctx.org_id)
    repos = await _repos(session, ctx.org_id)
    can_edit = await is_admin(request, ctx, session)
    view: dict[str, Any] = {
        "settings": settings.model_dump(),
        "can_edit": can_edit,
        "repositories": [
            {"id": str(r.id), "full_name": r.full_name, "provider": r.provider,
             "enabled": r.id in on}
            for r in repos
        ],
    }
    if ai and can_edit:
        view["ai"] = await asyncio.to_thread(_ai_view, ctx.org_id)
    return view


@router.patch("/settings", dependencies=admin)
async def patch_settings(
    request: Request, ctx: CtxDep, session: SessionDep, body: SettingsPatch
) -> dict[str, Any]:
    known = {r.id for r in await _repos(session, ctx.org_id)}
    if not set(body.repositories) <= known:
        raise HTTPException(404, "Repository not found.")
    try:
        await save_settings(session, ctx.org_id, body.settings, body.repositories)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(part) for part in first["loc"])
        raise HTTPException(422, f"{field}: {first['msg']}") from exc
    await AuditRepository(session).record(
        org_id=ctx.org_id, actor=ctx.actor or "unknown", action="ai_review.settings",
        target_type="ai_review_settings", target_id=str(ctx.org_id),
        payload={
            # The instructions are free text, so only say that they changed.
            "changed": {k: v for k, v in body.settings.items() if k != "instructions"},
            "instructions_changed": "instructions" in body.settings,
            "repositories": {str(k): v for k, v in body.repositories.items()},
        },
    )
    await session.commit()
    if body.settings.get("enabled") or any(body.repositories.values()):
        await enqueue(request, "sync_ai_reviews", str(ctx.org_id))
    return await get_settings(request, ctx, session)


def _ai_view(org_id: uuid.UUID) -> dict[str, Any]:
    """Which AI service reviews use, without its key."""
    found = ai_connection(org_id, None)
    if found is None:
        url = first_env("SELFREPAIR_REVIEW_LLM_URL", "SELFREPAIR_OLLABRIDGE_URL",
                        "OLLABRIDGE_BASE_URL", "OPENAI_BASE_URL")
        model = first_env("SELFREPAIR_REVIEW_MODEL") or None
        return {"source": "server" if url else None, "model": model, "models": [], "detail": ""}
    view: dict[str, Any] = {"source": found.source, "model": found.model, "models": [], "detail": found.detail}
    if found.source == "local" and found.base_url:
        probe = ollabridge_local.probe(found.base_url, found.token or "", timeout=3)
        view |= {"models": [m["id"] for m in probe["models"]], "detail": probe["detail"]}
    return view


async def _repos(session: AsyncSession, org_id: uuid.UUID) -> list[Repo]:
    stmt = (
        select(Repo)
        .where(Repo.org_id == org_id, Repo.archived_at.is_(None), Repo.provider.in_(PROVIDERS))
        .order_by(Repo.full_name)
    )
    return list((await session.execute(stmt)).scalars())


# ── one review ───────────────────────────────────────────────────────────────


class DraftBody(BaseModel):
    # Below GitHub's limit of 65,536 characters for one comment.
    markdown: str = Field(min_length=1, max_length=60_000)


async def _owned(
    session: AsyncSession, ctx: CtxDep, review_id: uuid.UUID
) -> tuple[AIReviewRequest, AIReview, Repo, AIReviewUserState | None]:
    stmt = (
        select(AIReviewRequest, AIReview, Repo, AIReviewUserState)
        .select_from(AIReview)
        .join(AIReviewRequest, AIReviewRequest.id == AIReview.request_id)
        .join(Repo, Repo.id == AIReviewRequest.repo_id)
        .outerjoin(
            AIReviewUserState,
            and_(
                AIReviewUserState.review_id == AIReview.id,
                AIReviewUserState.user_id == ctx.user_id,
            ),
        )
        .where(AIReview.id == review_id, AIReview.org_id == ctx.org_id,
               Repo.archived_at.is_(None))
    )
    row = (await session.execute(stmt)).one_or_none()
    if row is None:
        raise HTTPException(404, "Review not found.")
    return row


@router.get("/{review_id}")
async def get_review(
    ctx: CtxDep, session: SessionDep, can_edit: EditorFlag, review_id: uuid.UUID
) -> dict[str, Any]:
    req, review, repo, state = await _owned(session, ctx, review_id)
    settings, _ = await settings_for_repo(session, ctx.org_id, repo.id)
    findings = (
        await session.execute(
            select(AIReviewFinding).where(AIReviewFinding.review_id == review.id)
            .order_by(AIReviewFinding.position)
        )
    ).scalars()
    link = (repo.provider, repo.full_name, review.head_sha)
    latest = await session.get(AIReview, req.latest_review_id)
    view = {
        **_item(req, review, repo, state),
        "source_branch": req.source_branch,
        "target_branch": review.target_branch,
        "draft_request": req.draft,
        "checked_at": _iso(req.checked_at),
        "latest_review_id": str(req.latest_review_id),
        "latest_status": latest.status if latest else review.status,
        "current_sha": req.head_sha,
        "auto_review": settings.enabled,
        "can_edit": can_edit,
        "stage": review.stage,
        "skip_reason": review.skip_reason,
        "error": review.error,
        "summary": review.summary,
        "risk_level": review.risk_level,
        "recommendation": review.recommendation,
        "suggested_tests": review.suggested_tests or [],
        "limitations": review.limitations or [],
        "model_name": review.model_name,
        "duration_ms": review.duration_ms,
        "tokens_used": review.tokens_used,
        "changed_files": review.changed_files,
        "reviewed_files": review.reviewed_files,
        "additions": review.additions,
        "deletions": review.deletions,
        "skipped": review.skipped_paths or [],
        "findings": [
            {
                "id": str(f.id), "severity": f.severity, "category": f.category,
                "title": f.title, "file_path": f.file_path, "line_start": f.line_start,
                "line_end": f.line_end, "description": f.description, "impact": f.impact,
                "recommendation": f.recommendation, "suggested_code": f.suggested_code,
                "confidence": f.confidence, "context": f.context,
                "url": file_url(*link, f.file_path, f.line_start, f.line_end),
            }
            for f in findings
        ],
        "comment": None,
    }
    if can_edit and review.comment_markdown:
        view["comment"] = {
            "original": review.comment_markdown,
            "edited": state.draft_markdown if state else None,
        }
    return view


@router.get("/{review_id}/history")
async def history(ctx: CtxDep, session: SessionDep, review_id: uuid.UUID) -> dict[str, Any]:
    req, *_ = await _owned(session, ctx, review_id)
    rows = (
        await session.execute(
            select(AIReview, AIReviewUserState.draft_markdown.is_not(None))
            .outerjoin(
                AIReviewUserState,
                and_(
                    AIReviewUserState.review_id == AIReview.id,
                    AIReviewUserState.user_id == ctx.user_id,
                ),
            )
            .where(AIReview.request_id == req.id)
            .order_by(AIReview.created_at.desc())
            .limit(100)
        )
    ).all()
    return {
        "items": [
            {
                "id": str(r.id), "head_sha": r.head_sha, "status": r.status,
                "is_outdated": _is_outdated(req, r), "counts": _counts(r),
                "has_edited_draft": bool(edited),
                "created_at": _iso(r.created_at), "completed_at": _iso(r.completed_at),
            }
            for r, edited in rows
        ]
    }


@router.post("/{review_id}/retry", status_code=202, dependencies=editor)
async def retry(
    request: Request, ctx: CtxDep, session: SessionDep, review_id: uuid.UUID
) -> dict[str, str]:
    """Review the request's latest commit now, whatever the automatic settings say."""
    req, _review, repo, _state = await _owned(session, ctx, review_id)
    if req.state != "open":
        raise HTTPException(409, "This request is closed.")
    snap = RequestSnapshot(
        number=req.number, title=req.title, head_sha=req.head_sha,
        source_branch=req.source_branch, target_branch=req.target_branch, state=req.state,
        draft=req.draft, author=req.author, author_is_bot=req.author_is_bot,
        opened_at=aware(req.opened_at) if req.opened_at else None,
    )
    queued = await record(session, repo, snap, "manual")
    await _audit(session, ctx, "ai_review.requested", queued or review_id)
    await session.commit()
    if queued and not await enqueue(request, JOB, str(queued)):
        raise HTTPException(503, "The worker queue can't be reached. The review will start later.")
    return {"id": str(queued or review_id)}


@router.post("/{review_id}/cancel", dependencies=editor)
async def cancel(ctx: CtxDep, session: SessionDep, review_id: uuid.UUID) -> dict[str, str]:
    await _owned(session, ctx, review_id)
    done = await session.execute(
        update(AIReview).where(AIReview.id == review_id, AIReview.status.in_(ACTIVE))
        .values(status="cancelled", stage=None, error="Someone stopped this review.",
                completed_at=datetime.now(UTC))
    )
    if done.rowcount != 1:
        raise HTTPException(409, "This review isn't running.")
    await _audit(session, ctx, "ai_review.cancelled", review_id)
    await session.commit()
    return {"id": str(review_id)}


@router.post("/{review_id}/refresh", dependencies=[Depends(same_origin)])
async def refresh(
    request: Request, ctx: CtxDep, session: SessionDep, review_id: uuid.UUID
) -> dict[str, Any]:
    """Ask the provider whether this review is still about the latest commit."""
    req, review, repo, _state = await _owned(session, ctx, review_id)
    if req.checked_at and datetime.now(UTC) - aware(req.checked_at) < timedelta(seconds=15):
        return _freshness(req, review)
    try:
        factory = getattr(request.app.state, "ai_review_reader", None)
        reader = factory(repo) if factory else await reader_for(session, repo)
        snap = await reader.fetch(req.number)
    except ReadError as exc:
        return {"freshness": "unverified", "detail": str(exc),
                "latest_review_id": str(req.latest_review_id)}
    queued = await record(session, repo, snap, "push")
    await session.commit()
    if queued:
        await enqueue(request, JOB, str(queued), _defer_by=DEBOUNCE_SECONDS)
    return _freshness(req, review)


@router.post("/{review_id}/read", status_code=204, dependencies=[Depends(same_origin)])
async def mark_read(
    ctx: CtxDep, session: SessionDep, user: UserDep, review_id: uuid.UUID
) -> None:
    await _set_state(session, ctx, user, review_id, is_read=True)


@router.post("/{review_id}/unread", status_code=204, dependencies=[Depends(same_origin)])
async def mark_unread(
    ctx: CtxDep, session: SessionDep, user: UserDep, review_id: uuid.UUID
) -> None:
    await _set_state(session, ctx, user, review_id, is_read=False)


@router.patch("/{review_id}/draft", status_code=204, dependencies=editor)
async def save_draft(
    ctx: CtxDep, session: SessionDep, user: UserDep, review_id: uuid.UUID, body: DraftBody
) -> None:
    await _set_state(session, ctx, user, review_id, draft_markdown=body.markdown)


@router.delete("/{review_id}/draft", status_code=204, dependencies=editor)
async def reset_draft(
    ctx: CtxDep, session: SessionDep, user: UserDep, review_id: uuid.UUID
) -> None:
    await _set_state(session, ctx, user, review_id, draft_markdown=None)


async def _set_state(
    session: AsyncSession, ctx: CtxDep, user: uuid.UUID, review_id: uuid.UUID, **values: Any
) -> None:
    *_rest, state = await _owned(session, ctx, review_id)
    if state is None:
        try:
            async with session.begin_nested():
                session.add(AIReviewUserState(user_id=user, review_id=review_id, **values))
            await session.commit()
            return
        except IntegrityError:
            pass  # another tab created it just now: update it instead
    await session.execute(
        update(AIReviewUserState)
        .where(AIReviewUserState.user_id == user, AIReviewUserState.review_id == review_id)
        .values(updated_at=datetime.now(UTC), **values)
    )
    await session.commit()


async def _audit(session: AsyncSession, ctx: CtxDep, action: str, review_id: uuid.UUID) -> None:
    await AuditRepository(session).record(
        org_id=ctx.org_id, actor=ctx.actor or "unknown", action=action,
        target_type="ai_review", target_id=str(review_id),
    )


# ── views ────────────────────────────────────────────────────────────────────


def _item(
    req: AIReviewRequest, review: AIReview, repo: Repo, state: AIReviewUserState | None
) -> dict[str, Any]:
    done = review.status in DONE
    return {
        "id": str(review.id),
        "request_id": str(req.id),
        "repo_id": str(repo.id),
        "repo": repo.full_name,
        "provider": repo.provider,
        "number": req.number,
        "title": req.title,
        "author": req.author,
        "url": request_url(repo.provider, repo.full_name, req.number),
        "request_state": req.state,
        "head_sha": review.head_sha,
        "status": review.status,
        "is_outdated": _is_outdated(req, review),
        "counts": _counts(review),
        "is_unread": done and req.state == "open" and not (state and state.is_read),
        "has_edited_draft": bool(state and state.draft_markdown),
        "updated_at": _iso(req.last_activity_at),
        "completed_at": _iso(review.completed_at),
    }


def _freshness(req: AIReviewRequest, review: AIReview) -> dict[str, Any]:
    return {
        "freshness": "outdated" if _is_outdated(req, review) else "latest",
        "detail": "", "latest_review_id": str(req.latest_review_id), "state": req.state,
    }


def _is_outdated(req: AIReviewRequest, review: AIReview) -> bool:
    return (review.head_sha, review.target_branch) != (req.head_sha, req.target_branch)


def _counts(review: AIReview) -> dict[str, int]:
    return {
        "critical": review.critical_count, "warning": review.warning_count,
        "suggestion": review.suggestion_count,
    }


def _iso(value: datetime | None) -> str | None:
    return aware(value).isoformat() if value else None


__all__ = ["router"]
