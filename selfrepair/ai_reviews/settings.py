"""Workspace and per-repository settings for AI Reviews. Everything starts off."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.persistence.ai_review_models import AIReviewSettingsRow

Severity = Literal["critical", "warning", "suggestion"]
Language = Literal["English", "Italian", "Spanish", "French", "German", "Dutch", "Danish"]


class AIReviewSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    review_on_open: bool = True
    review_on_push: bool = True
    include_drafts: bool = False
    include_bots: bool = False
    model: str | None = Field(default=None, max_length=200)
    max_files: int = Field(default=100, ge=1, le=300)
    max_diff_chars: int = Field(default=200_000, ge=10_000, le=600_000)
    language: Language = "English"
    verbosity: Literal["concise", "detailed"] = "concise"
    min_severity: Severity = "suggestion"
    instructions: str = Field(default="", max_length=2000)
    # Per repository and day (UTC). 0 means no limit.
    daily_token_limit: int = Field(default=500_000, ge=0, le=100_000_000)


async def _rows(session: AsyncSession, org_id: uuid.UUID) -> dict[Any, AIReviewSettingsRow]:
    stmt = select(AIReviewSettingsRow).where(AIReviewSettingsRow.org_id == org_id)
    return {row.repo_id: row for row in (await session.execute(stmt)).scalars()}


async def workspace_settings(
    session: AsyncSession, org_id: uuid.UUID
) -> tuple[AIReviewSettings, set[uuid.UUID]]:
    """The workspace settings and the repositories that are switched on."""
    rows = await _rows(session, org_id)
    org = rows.pop(None, None)
    on = {repo_id for repo_id, row in rows.items() if row.config.get("enabled")}
    return AIReviewSettings.model_validate(org.config if org else {}), on


async def settings_for_repo(
    session: AsyncSession, org_id: uuid.UUID, repo_id: uuid.UUID
) -> tuple[AIReviewSettings, datetime | None]:
    """Effective settings, and since when this repository is reviewed automatically."""
    rows = await _rows(session, org_id)
    org, repo = rows.get(None), rows.get(repo_id)
    config = AIReviewSettings.model_validate(org.config if org else {})
    on = config.enabled and repo is not None and bool(repo.config.get("enabled"))
    since = None
    if on:
        times = [aware(r.enabled_at) for r in (org, repo) if r is not None and r.enabled_at]
        since = max(times, default=None)
    return config.model_copy(update={"enabled": on}), since


async def save_settings(
    session: AsyncSession,
    org_id: uuid.UUID,
    changes: dict[str, Any],
    repositories: dict[uuid.UUID, bool],
) -> None:
    rows = await _rows(session, org_id)

    def put(repo_id: uuid.UUID | None, config: dict[str, Any]) -> None:
        row = rows.get(repo_id)
        if row is None:
            row = AIReviewSettingsRow(org_id=org_id, repo_id=repo_id, config={})
            session.add(row)
        if config.get("enabled") and not (row.config or {}).get("enabled"):
            row.enabled_at = datetime.now(UTC)
        row.config = config

    if changes:
        current = rows[None].config if None in rows else {}
        merged = AIReviewSettings.model_validate({**current, **changes})
        put(None, merged.model_dump())
    for repo_id, enabled in repositories.items():
        put(repo_id, {"enabled": enabled})
    await session.flush()


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)
