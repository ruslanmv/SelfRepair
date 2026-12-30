"""When to review a request, and doing it.

A webhook, the periodic sync or a person calls `record`, which queues at most
one review per commit. The worker calls `run_review`. Both lock the request
row, so rapid pushes and parallel workers can't produce duplicates.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.ai_reviews.comment import write_comment
from selfrepair.ai_reviews.engine import PrivateReviewEngine, Report, choose_files, surroundings
from selfrepair.ai_reviews.reader import (
    PROVIDERS,
    ReadError,
    ReadLater,
    RequestReader,
    RequestSnapshot,
    github_snapshot,
    gitlab_hook_snapshot,
    reader_for,
)
from selfrepair.ai_reviews.settings import AIReviewSettings, aware, settings_for_repo
from selfrepair.connectors.runtime import ResolvedService, resolve_local_llm, resolve_service
from selfrepair.persistence.ai_review_models import (
    AIReview,
    AIReviewFinding,
    AIReviewRequest,
    AIReviewSettingsRow,
)
from selfrepair.persistence.models import Repo
from selfrepair.persistence.repositories.audit import AuditRepository
from selfrepair.reviewer.credentials import first_env
from selfrepair.reviewer.schemas import DiffFile, EngineUnavailable

logger = logging.getLogger(__name__)

JOB = "run_ai_review"
# Pushes that follow each other within this time are reviewed once.
DEBOUNCE_SECONDS = 20
MAX_ATTEMPTS = 3
_BACKOFF = (60, 300)
_STUCK = timedelta(minutes=45)
_LOST = timedelta(minutes=10)
ACTIVE = ("queued", "reviewing")
DONE = ("complete", "partial")
_GUIDES = ("AGENTS.md", "CONTRIBUTING.md")
_SOURCE_FILES = 8

_GITHUB_TRIGGERS = {
    "opened": "opened", "reopened": "opened", "ready_for_review": "opened",
    "synchronize": "push", "edited": "push", "closed": "push", "converted_to_draft": "push",
}
_GITLAB_TRIGGERS = {
    "open": "opened", "reopen": "opened", "update": "push", "close": "push", "merge": "push",
}

Enqueue = Callable[..., Awaitable[Any]]


def _now() -> datetime:
    return datetime.now(UTC)


# ── deciding ─────────────────────────────────────────────────────────────────


def _skip_reason(
    settings: AIReviewSettings,
    snap: RequestSnapshot,
    trigger: str,
    *,
    seen: bool,
    since: datetime | None,
) -> str | None:
    """Why not to review this automatically. A person's request is never skipped."""
    if trigger == "manual":
        return None
    if not settings.enabled:
        return "disabled"
    if snap.draft and not settings.include_drafts:
        return "draft"
    if snap.author_is_bot and not settings.include_bots:
        return "bot"
    if trigger == "sync":
        if not seen and snap.opened_at and since and snap.opened_at < since:
            return "opened_before"
        trigger = "push" if seen else "opened"
    if trigger == "opened" and not settings.review_on_open:
        return "open_off"
    if trigger == "push" and not settings.review_on_push:
        return "push_off"
    return None


async def record(
    session: AsyncSession, repo: Repo, snap: RequestSnapshot, trigger: str
) -> uuid.UUID | None:
    """Save what the provider said and queue a review when one is due.

    Returns the queued review's id. The caller commits, then enqueues it.
    """
    settings, since = await settings_for_repo(session, repo.org_id, repo.id)
    req = (
        await session.execute(
            select(AIReviewRequest)
            .where(AIReviewRequest.repo_id == repo.id, AIReviewRequest.number == snap.number)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if req is None:
        # Keep nothing about repositories that are switched off, or about
        # requests that were already closed when we first heard of them.
        if (not settings.enabled and trigger != "manual") or snap.state != "open":
            return None
        req = AIReviewRequest(
            org_id=repo.org_id, repo_id=repo.id, number=snap.number, head_sha=snap.head_sha
        )
        session.add(req)
        seen = moved = reopened = False
    else:
        seen = True
        moved = (req.head_sha, req.target_branch) != (snap.head_sha, snap.target_branch)
        reopened = req.state != "open"
    changed = moved or not seen or req.state != snap.state
    _apply(req, snap)
    req.checked_at = _now()
    if changed:
        req.last_activity_at = _now()
    await session.flush()

    if snap.state != "open":
        await _cancel_active(session, req.id, "The request was closed.")
        return None
    current = (
        await session.execute(
            select(AIReview).where(
                AIReview.request_id == req.id,
                AIReview.head_sha == req.head_sha,
                AIReview.target_branch == req.target_branch,
            )
        )
    ).scalar_one_or_none()
    if current is not None:
        req.latest_review_id = current.id
        # Cancelled because it was closed or replaced, and now it is back.
        revived = current.status == "cancelled" and (moved or reopened)
        if current.status != "skipped" and trigger != "manual" and not revived:
            return None  # this commit was handled already
        if current.status in ACTIVE:
            return current.id
    if moved:
        await _cancel_active(session, req.id, "New commits arrived.", keep_queued=current is None)

    reason = _skip_reason(settings, snap, trigger, seen=seen, since=since)
    if reason:
        if current is not None:
            current.skip_reason = reason
        elif req.latest_review_id is None:
            current = _new_review(req, trigger, status="skipped")
            current.skip_reason = reason
            session.add(current)
            await session.flush()
            req.latest_review_id = current.id
        return None

    if current is None:
        # A review that hasn't started yet moves to the newest commit.
        current = (
            await session.execute(
                select(AIReview).where(
                    AIReview.request_id == req.id, AIReview.status == "queued"
                )
            )
        ).scalars().first()
        if current is None:
            current = _new_review(req, trigger)
            session.add(current)
        else:
            current.head_sha, current.target_branch = req.head_sha, req.target_branch
    if trigger == "manual":
        current.attempts = 0
        current.trigger = "manual"
    current.status, current.skip_reason, current.error, current.stage = "queued", None, None, None
    current.created_at = _now()
    await session.flush()
    req.latest_review_id = current.id
    req.last_activity_at = _now()
    return current.id


def _apply(req: AIReviewRequest, snap: RequestSnapshot) -> None:
    req.title, req.head_sha = snap.title, snap.head_sha
    req.source_branch, req.target_branch = snap.source_branch, snap.target_branch
    req.state, req.draft = snap.state, snap.draft
    if snap.author:
        req.author, req.author_is_bot = snap.author[:255], snap.author_is_bot
    req.opened_at = snap.opened_at or req.opened_at


def _new_review(req: AIReviewRequest, trigger: str, status: str = "queued") -> AIReview:
    return AIReview(
        org_id=req.org_id, request_id=req.id, head_sha=req.head_sha,
        target_branch=req.target_branch, trigger=trigger, status=status,
    )


async def _cancel_active(
    session: AsyncSession, request_id: uuid.UUID, why: str, *, keep_queued: bool = False
) -> None:
    await session.execute(
        update(AIReview)
        .where(
            AIReview.request_id == request_id,
            AIReview.status.in_(("reviewing",) if keep_queued else ACTIVE),
        )
        .values(status="cancelled", error=why, stage=None, completed_at=_now())
    )


# ── webhooks and sync ────────────────────────────────────────────────────────


async def handle_webhook(
    sessionmaker: Any, enqueue: Enqueue | None, provider: str, payload: dict[str, Any]
) -> int:
    """Record a pull or merge request event. Returns how many reviews it queued.

    The route has already checked the signature. Anything unexpected in the
    payload is ignored: it must not stop the other webhook handlers.
    """
    try:
        if provider == "github":
            trigger = _GITHUB_TRIGGERS.get(str(payload.get("action")))
            name = payload["repository"]["full_name"]
            snap = github_snapshot(payload["pull_request"]) if trigger else None
            installation = (payload.get("installation") or {}).get("id")
        else:
            trigger = _GITLAB_TRIGGERS.get(str(payload["object_attributes"].get("action")))
            name = payload["project"]["path_with_namespace"]
            snap = gitlab_hook_snapshot(payload) if trigger else None
            installation = None
    except (KeyError, TypeError, ValueError, AttributeError):
        logger.info("ai review ignored a malformed %s event", provider)
        return 0
    if trigger is None or snap is None:
        return 0
    async with sessionmaker() as session:
        repos = (
            await session.execute(
                select(Repo).where(
                    Repo.provider == provider, Repo.full_name == name, Repo.archived_at.is_(None)
                )
            )
        ).scalars().all()
    queued = 0
    for repo in repos:
        if installation and repo.github_installation_id not in {None, installation}:
            continue
        queued += bool(await _record_and_enqueue(sessionmaker, enqueue, repo.id, snap, trigger))
    return queued


async def _record_and_enqueue(
    sessionmaker: Any,
    enqueue: Enqueue | None,
    repo_id: uuid.UUID,
    snap: RequestSnapshot,
    trigger: str,
) -> uuid.UUID | None:
    for attempt in (1, 2):
        async with sessionmaker() as session:
            repo = await session.get(Repo, repo_id)
            try:
                review_id = await record(session, repo, snap, trigger)
                await session.commit()
            except IntegrityError:
                # Another worker recorded the same request at the same moment.
                if attempt == 2:
                    raise
                continue
        if review_id and enqueue:
            await enqueue(JOB, str(review_id), _defer_by=DEBOUNCE_SECONDS)
        return review_id
    return None


async def sync_requests(ctx: dict[str, Any], org_id: str | None = None) -> str:
    """Look for new requests and commits without webhooks, and rescue lost jobs."""
    sessionmaker, enqueue = ctx["sessionmaker"], _enqueue(ctx)
    await _rescue(sessionmaker, enqueue)
    async with sessionmaker() as session:
        stmt = (
            select(Repo)
            .join(AIReviewSettingsRow, AIReviewSettingsRow.repo_id == Repo.id)
            .where(Repo.archived_at.is_(None), Repo.provider.in_(PROVIDERS))
        )
        if org_id:
            stmt = stmt.where(Repo.org_id == uuid.UUID(org_id))
        repos = (await session.execute(stmt)).scalars().all()
    queued = checked = 0
    for repo in repos:
        async with sessionmaker() as session:
            settings, _ = await settings_for_repo(session, repo.org_id, repo.id)
            if not settings.enabled:
                continue
            known = set(
                (
                    await session.execute(
                        select(AIReviewRequest.number).where(
                            AIReviewRequest.repo_id == repo.id, AIReviewRequest.state == "open"
                        )
                    )
                ).scalars()
            )
            try:
                reader = await _reader(ctx, session, repo)
            except ReadError as exc:
                logger.info("ai review sync skipped repo=%s: %s", repo.id, exc)
                continue
        try:
            snaps, complete = await reader.list_open()
            if complete:
                # Known as open, but no longer in the full list: closed since.
                gone = sorted(known - {s.number for s in snaps})[:10]
                snaps += [await reader.fetch(number) for number in gone]
        except ReadError as exc:
            logger.info("ai review sync skipped repo=%s: %s", repo.id, exc)
            continue
        checked += 1
        for snap in snaps:
            queued += bool(
                await _record_and_enqueue(sessionmaker, enqueue, repo.id, snap, "sync")
            )
    return f"checked {checked}, queued {queued}"


async def _rescue(sessionmaker: Any, enqueue: Enqueue | None) -> None:
    """Queue again what a stopped worker or an unreachable queue left behind."""
    async with sessionmaker() as session:
        stuck = (AIReview.status == "reviewing") & (AIReview.started_at < _now() - _STUCK)
        await session.execute(
            update(AIReview).where(stuck, AIReview.attempts >= MAX_ATTEMPTS)
            .values(status="failed", stage=None, error="The review was interrupted.")
        )
        await session.execute(
            update(AIReview).where(stuck, AIReview.attempts < MAX_ATTEMPTS)
            .values(status="queued", stage=None)
        )
        lost = (
            await session.execute(
                select(AIReview.id).where(
                    AIReview.status == "queued", AIReview.created_at < _now() - _LOST
                )
            )
        ).scalars().all()
        await session.commit()
    if enqueue is not None:
        for review_id in lost:
            await enqueue(JOB, str(review_id))


# ── reviewing ────────────────────────────────────────────────────────────────


async def run_review(ctx: dict[str, Any], review_id: str) -> str:
    """Review one queued commit. Returns the review's status, or `ignored`."""
    sessionmaker = ctx["sessionmaker"]
    rid = uuid.UUID(review_id)
    began = time.monotonic()
    async with sessionmaker() as session:
        # Only one worker gets past this.
        claimed = await session.execute(
            update(AIReview).where(AIReview.id == rid, AIReview.status == "queued")
            .values(status="reviewing", stage="fetching_diff", started_at=_now(),
                    completed_at=None, error=None, attempts=AIReview.attempts + 1)
        )
        await session.commit()
        if claimed.rowcount != 1:
            return "ignored"
        review = await session.get(AIReview, rid)
        req = await session.get(AIReviewRequest, review.request_id)
        repo = await session.get(Repo, req.repo_id)
        settings, since = await settings_for_repo(session, repo.org_id, repo.id)
    # Tells our own attempt from a later one, if this one is given up on.
    mine = (AIReview.id == rid, AIReview.status == "reviewing",
            AIReview.attempts == review.attempts)
    engine: PrivateReviewEngine | None = None
    try:
        if repo.archived_at is not None:
            return await _end(ctx, mine, "cancelled", "This repository was disconnected.")
        async with sessionmaker() as session:
            reader = await _reader(ctx, session, repo)
        snap = await reader.fetch(req.number)
        stop = await _catch_up(sessionmaker, repo, review, snap, settings, since, mine)
        if stop:
            return stop
        if await _over_limit(sessionmaker, repo, settings):
            return await _end(
                ctx, mine, "skipped", "This repository used its AI tokens for today.",
                skip_reason="daily_limit",
            )
        base = snap.base_sha or snap.target_branch
        files, cut_off = await reader.diff(base, snap.head_sha)
        sources, guides = await _read_context(reader, files, settings, base, snap.head_sha)
        if not await _stage(sessionmaker, mine, "analyzing"):
            return "cancelled"
        engine = await _engine(ctx, repo.org_id, settings)
        report = await asyncio.to_thread(
            engine.run, snap, files, settings,
            cut_off=cut_off, sources=sources, guidelines=guides,
        )
        if not await _stage(sessionmaker, mine, "generating_comment"):
            return "cancelled"
        comment = write_comment(
            report, snap.head_sha, settings.language, settings.verbosity == "detailed"
        )
        return await _save(
            ctx, mine, repo, report, comment, files, engine,
            int((time.monotonic() - began) * 1000),
        )
    except ReadLater as exc:
        return await _retry_later(ctx, mine, review, str(exc), exc.wait)
    except ReadError as exc:
        return await _end(ctx, mine, "failed", str(exc))
    except EngineUnavailable as exc:
        logger.warning("ai review has no answer review=%s reason=%s", rid, exc.reason)
        return await _end(ctx, mine, "failed", _model_problem(exc.reason),
                          tokens_used=engine.tokens_used if engine else 0)
    except Exception as exc:  # noqa: BLE001 - never leave a review "reviewing"
        # The type only: a message could quote private code.
        logger.error("ai review failed review=%s error=%s", rid, type(exc).__name__)
        return await _end(ctx, mine, "failed", "Something went wrong while reviewing. Try again.")


async def _catch_up(
    sessionmaker: Any, repo: Repo, review: AIReview, snap: RequestSnapshot,
    settings: AIReviewSettings, since: datetime | None, mine: tuple[Any, ...],
) -> str | None:
    """Switch to the request's newest commit. Returns a status when there's nothing to do."""
    async with sessionmaker() as session:
        req = await session.get(AIReviewRequest, review.request_id, with_for_update=True)
        _apply(req, snap)
        req.checked_at = _now()
        values: dict[str, Any] = {"base_sha": snap.base_sha}
        reason = _skip_reason(settings, snap, review.trigger, seen=True, since=since)
        if snap.state != "open":
            values = {"status": "cancelled", "error": "The request was closed."}
        elif reason:
            values = {"status": "skipped", "skip_reason": reason}
        elif (review.head_sha, review.target_branch) != (snap.head_sha, snap.target_branch):
            other = (
                await session.execute(
                    select(AIReview).where(
                        AIReview.request_id == req.id, AIReview.head_sha == snap.head_sha,
                        AIReview.target_branch == snap.target_branch,
                    )
                )
            ).scalar_one_or_none()
            if other is not None:
                req.latest_review_id = other.id
                values = {"status": "cancelled", "error": "New commits arrived."}
            else:
                values |= {"head_sha": snap.head_sha, "target_branch": snap.target_branch}
        if "status" in values:
            values |= {"stage": None, "completed_at": _now()}
        done = await session.execute(update(AIReview).where(*mine).values(**values))
        await session.commit()
        if done.rowcount != 1:
            return "cancelled"
        return values.get("status")


async def _read_context(
    reader: RequestReader, files: list[DiffFile], settings: AIReviewSettings, base: str, head: str
) -> tuple[dict[str, str], str]:
    """Unchanged code around the changes, and the target branch's guidelines.

    Guidelines come from the base commit, so a request can't bring its own.
    Both only help the review: without them it still runs.
    """
    diff, _ = choose_files(files, settings)
    sources: dict[str, str] = {}
    guides: list[str] = []
    try:
        for item in diff.files[:_SOURCE_FILES]:
            if item.status != "added" and (text := await reader.file(item.path, head)):
                sources[item.path] = surroundings(item, text)
        for name in _GUIDES:
            if text := await reader.file(name, base):
                guides.append(f"{name}:\n{text[:3000]}")
    except ReadError as exc:
        logger.info("ai review continues without extra context: %s", exc)
    return sources, "\n\n".join(guides)


async def _engine(
    ctx: dict[str, Any], org_id: uuid.UUID, settings: AIReviewSettings
) -> PrivateReviewEngine:
    factory = ctx.get("ai_review_engine")
    if factory is not None:
        return factory(settings)
    connection = await asyncio.to_thread(ai_connection, org_id, settings.model)
    return PrivateReviewEngine(connection=connection, model=settings.model)


def ai_connection(org_id: uuid.UUID, model: str | None) -> ResolvedService | None:
    """The workspace's AI service. None means: use the server's own settings."""
    local = resolve_local_llm(org_id)
    if local is not None:
        return ResolvedService(
            local.provider, local.base_url, local.token, local.source, local.detail,
            model or local.model,
        )
    cloud = resolve_service("ollabridge", org_id=str(org_id))
    if cloud.source == "saved" and cloud.token:
        return ResolvedService(
            cloud.provider, cloud.base_url, cloud.token, cloud.source, cloud.detail,
            model or first_env("SELFREPAIR_REVIEW_MODEL") or None,
        )
    return None


async def _over_limit(sessionmaker: Any, repo: Repo, settings: AIReviewSettings) -> bool:
    if not settings.daily_token_limit:
        return False
    midnight = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    async with sessionmaker() as session:
        used = await session.scalar(
            select(func.coalesce(func.sum(AIReview.tokens_used), 0))
            .join(AIReviewRequest, AIReviewRequest.id == AIReview.request_id)
            .where(AIReviewRequest.repo_id == repo.id, AIReview.completed_at >= midnight)
        )
    return used >= settings.daily_token_limit


async def _stage(sessionmaker: Any, mine: tuple[Any, ...], stage: str) -> bool:
    """False when the review was cancelled or replaced in the meantime."""
    async with sessionmaker() as session:
        done = await session.execute(update(AIReview).where(*mine).values(stage=stage))
        await session.commit()
        return done.rowcount == 1


async def _save(
    ctx: dict[str, Any], mine: tuple[Any, ...], repo: Repo, report: Report, comment: str,
    files: list[DiffFile], engine: PrivateReviewEngine, duration_ms: int,
) -> str:
    counts = {
        f"{level}_count": sum(f.severity == level for f in report.findings)
        for level in ("critical", "warning", "suggestion")
    }
    lines = [line.side for item in files for line in item.lines]
    status = "partial" if report.partial else "complete"
    async with ctx["sessionmaker"]() as session:
        done = await session.execute(
            update(AIReview).where(*mine).values(
                status=status, stage=None, summary=report.summary, risk_level=report.risk_level,
                recommendation=report.recommendation, comment_markdown=comment,
                suggested_tests=report.suggested_tests, limitations=report.limitations,
                model_name=(engine.model_id or None), changed_files=report.changed_files,
                reviewed_files=report.reviewed_files, skipped_paths=report.skipped[:200],
                additions=lines.count("RIGHT"), deletions=lines.count("LEFT"),
                tokens_used=AIReview.tokens_used + engine.tokens_used, duration_ms=duration_ms,
                completed_at=_now(), **counts,
            )
        )
        if done.rowcount != 1:
            await session.rollback()
            return "cancelled"
        review_id = await session.scalar(select(AIReview.id).where(mine[0]))
        await session.execute(
            delete(AIReviewFinding).where(AIReviewFinding.review_id == review_id)
        )
        session.add_all(
            AIReviewFinding(review_id=review_id, position=i, **asdict(item))
            for i, item in enumerate(report.findings)
        )
        await session.execute(
            update(AIReviewRequest).where(AIReviewRequest.latest_review_id == review_id)
            .values(last_activity_at=_now())
        )
        await AuditRepository(session).record(
            org_id=repo.org_id, actor="worker", action="ai_review.finished",
            target_type="ai_review", target_id=str(review_id),
            payload={"status": status, "model": engine.model_id, "tokens": engine.tokens_used,
                     "files": report.reviewed_files, **counts},
        )
        await session.commit()
    return status


async def _end(
    ctx: dict[str, Any], mine: tuple[Any, ...], status: str, message: str, **values: Any
) -> str:
    async with ctx["sessionmaker"]() as session:
        tokens = values.pop("tokens_used", 0)
        done = await session.execute(
            update(AIReview).where(*mine).values(
                status=status, stage=None, error=message, completed_at=_now(),
                tokens_used=AIReview.tokens_used + tokens, **values,
            )
        )
        if done.rowcount == 1:
            review = (await session.execute(select(AIReview).where(mine[0]))).scalar_one()
            await AuditRepository(session).record(
                org_id=review.org_id, actor="worker", action="ai_review.finished",
                target_type="ai_review", target_id=str(review.id),
                payload={"status": status, "reason": message},
            )
        await session.commit()
        return status if done.rowcount == 1 else "cancelled"


async def _retry_later(
    ctx: dict[str, Any], mine: tuple[Any, ...], review: AIReview, message: str, wait: float
) -> str:
    enqueue = _enqueue(ctx)
    if review.attempts >= MAX_ATTEMPTS or enqueue is None:
        return await _end(ctx, mine, "failed", message)
    async with ctx["sessionmaker"]() as session:
        done = await session.execute(
            update(AIReview).where(*mine)
            .values(status="queued", stage=None, error=message, created_at=_now())
        )
        await session.commit()
    if done.rowcount != 1:
        return "cancelled"
    delay = max(_BACKOFF[review.attempts - 1], min(wait, 900))
    await enqueue(JOB, str(review.id), _defer_by=delay)
    return "queued"


def _model_problem(reason: str) -> str:
    if "not configured" in reason:
        return (
            "No AI model is set up. Connect OllaBridge under Connections, "
            "or choose a model in the auto-review settings."
        )
    if "refused the key" in reason:
        return "The AI service refused its key. Check it under Connections."
    if "timeout" in reason or "busy" in reason or "time budget" in reason:
        return "The AI model didn't answer in time. Try again later."
    if "endpoint returned" in reason:
        return (
            "The AI service returned an error. Check that the chosen model works, "
            "or choose another one in the auto-review settings."
        )
    if any(word in reason for word in ("JSON", "reply", "findings", "unexpected")):
        return "The AI model's answer couldn't be used. Try again, or choose another model."
    return "The AI service can't be reached. Check it under Connections."


def _enqueue(ctx: dict[str, Any]) -> Enqueue | None:
    redis = ctx.get("redis")
    return redis.enqueue_job if redis is not None else None


async def _reader(ctx: dict[str, Any], session: AsyncSession, repo: Repo) -> RequestReader:
    factory = ctx.get("ai_review_reader")
    if factory is not None:
        return factory(repo)
    return await reader_for(session, repo, ctx.get("github_app"))


__all__ = [
    "ACTIVE", "DONE", "JOB", "aware", "handle_webhook", "record", "run_review", "sync_requests",
]
