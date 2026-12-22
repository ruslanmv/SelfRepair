"""ORM models for AI Reviews: private drafts for pull and merge requests.

Separate from `review_run`, which backs the `SelfRepair / Review` check that is
posted to the provider. Nothing in these tables is ever sent anywhere.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from selfrepair.persistence.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _ref(target: str, *, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete="CASCADE"), nullable=nullable
    )


class AIReviewRequest(Base):
    """A pull or merge request, as last seen at the provider."""

    __tablename__ = "ai_review_request"

    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _ref("org.id")
    repo_id: Mapped[uuid.UUID] = _ref("repo.id")
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    author: Mapped[str | None] = mapped_column(String(255))
    author_is_bot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    target_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    head_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    draft: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The review shown in the inbox. It is outdated when its commit or target
    # branch is no longer the request's.
    latest_review_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the provider last told us what the current commit is.
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("repo_id", "number", name="uq_ai_review_request"),
        Index("ix_ai_review_request_inbox", "org_id", "state", "last_activity_at"),
    )


class AIReview(Base):
    """One review of one commit of a request. Older ones are the history."""

    __tablename__ = "ai_review"

    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _ref("org.id")
    request_id: Mapped[uuid.UUID] = _ref("ai_review_request.id")
    head_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    base_sha: Mapped[str | None] = mapped_column(String(64))
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="opened")
    # queued, reviewing, complete, partial, failed, skipped or cancelled.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    stage: Mapped[str | None] = mapped_column(String(32))
    skip_reason: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[str | None] = mapped_column(Text)
    risk_level: Mapped[str | None] = mapped_column(String(16))
    recommendation: Mapped[str | None] = mapped_column(String(32))
    comment_markdown: Mapped[str | None] = mapped_column(Text)
    suggested_tests: Mapped[list[str] | None] = mapped_column(JSONB)
    limitations: Mapped[list[str] | None] = mapped_column(JSONB)
    model_name: Mapped[str | None] = mapped_column(String(200))
    critical_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suggestion_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    changed_files: Mapped[int | None] = mapped_column(Integer)
    reviewed_files: Mapped[int | None] = mapped_column(Integer)
    additions: Mapped[int | None] = mapped_column(Integer)
    deletions: Mapped[int | None] = mapped_column(Integer)
    skipped_paths: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # Two workers can't review the same commit twice.
        UniqueConstraint("request_id", "head_sha", "target_branch", name="uq_ai_review_commit"),
        Index("ix_ai_review_status", "org_id", "status"),
    )


class AIReviewFinding(Base):
    __tablename__ = "ai_review_finding"

    id: Mapped[uuid.UUID] = _pk()
    review_id: Mapped[uuid.UUID] = _ref("ai_review.id")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    line_start: Mapped[int] = mapped_column(Integer, nullable=False)
    line_end: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    impact: Mapped[str | None] = mapped_column(Text)
    recommendation: Mapped[str | None] = mapped_column(Text)
    suggested_code: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[str] = mapped_column(String(8), nullable=False, default="medium")
    # A few redacted diff lines around the finding, not the whole file.
    context: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_ai_review_finding_review", "review_id", "position"),)


class AIReviewUserState(Base):
    """What one person read and edited. Never shown to anyone else."""

    __tablename__ = "ai_review_user_state"

    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = _ref("user_account.id")
    review_id: Mapped[uuid.UUID] = _ref("ai_review.id")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    draft_markdown: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "review_id", name="uq_ai_review_user_state"),
        Index("ix_ai_review_user_state_review", "review_id"),
    )


class AIReviewSettingsRow(Base):
    """Workspace settings (`repo_id` null) or one repository's switch."""

    __tablename__ = "ai_review_settings"

    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _ref("org.id")
    repo_id: Mapped[uuid.UUID | None] = _ref("repo.id", nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # When automatic reviews were last switched on; older requests are listed
    # but not reviewed until someone asks.
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    __table_args__ = (
        Index("uq_ai_review_settings_org", "org_id", unique=True,
              postgresql_where=text("repo_id IS NULL"), sqlite_where=text("repo_id IS NULL")),
        Index("uq_ai_review_settings_repo", "org_id", "repo_id", unique=True,
              postgresql_where=text("repo_id IS NOT NULL"),
              sqlite_where=text("repo_id IS NOT NULL")),
    )
