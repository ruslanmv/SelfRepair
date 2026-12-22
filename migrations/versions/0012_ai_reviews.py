"""AI Reviews: private drafts for pull and merge requests

Revision ID: 0012_ai_reviews
Revises: 0011_connection_model
Create Date: 2026-12-22

New tables only. Existing tables are not changed.
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0012_ai_reviews"
down_revision: str | Sequence[str] | None = "0011_connection_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.Column:
    return sa.Column("id", UUID(as_uuid=True), primary_key=True)


def _ref(name: str, target: str, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name, UUID(as_uuid=True), sa.ForeignKey(target, ondelete="CASCADE"), nullable=nullable
    )


def _time(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _count(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), nullable=False, server_default="0")


def upgrade() -> None:
    op.create_table(
        "ai_review_request",
        _id(), _ref("org_id", "org.id"), _ref("repo_id", "repo.id"),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("author", sa.String(255)),
        sa.Column("author_is_bot", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source_branch", sa.String(255), nullable=False),
        sa.Column("target_branch", sa.String(255), nullable=False),
        sa.Column("head_sha", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("draft", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("latest_review_id", UUID(as_uuid=True)),
        _time("opened_at"), _time("checked_at"), _time("last_activity_at", nullable=False),
        sa.UniqueConstraint("repo_id", "number", name="uq_ai_review_request"),
    )
    op.create_index(
        "ix_ai_review_request_inbox", "ai_review_request", ["org_id", "state", "last_activity_at"]
    )
    op.create_table(
        "ai_review",
        _id(), _ref("org_id", "org.id"), _ref("request_id", "ai_review_request.id"),
        sa.Column("head_sha", sa.String(64), nullable=False),
        sa.Column("target_branch", sa.String(255), nullable=False),
        sa.Column("base_sha", sa.String(64)),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("stage", sa.String(32)),
        sa.Column("skip_reason", sa.String(32)),
        _count("attempts"),
        sa.Column("summary", sa.Text()),
        sa.Column("risk_level", sa.String(16)),
        sa.Column("recommendation", sa.String(32)),
        sa.Column("comment_markdown", sa.Text()),
        sa.Column("suggested_tests", JSONB()),
        sa.Column("limitations", JSONB()),
        sa.Column("model_name", sa.String(200)),
        _count("critical_count"), _count("warning_count"), _count("suggestion_count"),
        sa.Column("changed_files", sa.Integer()),
        sa.Column("reviewed_files", sa.Integer()),
        sa.Column("additions", sa.Integer()),
        sa.Column("deletions", sa.Integer()),
        sa.Column("skipped_paths", JSONB()),
        _count("tokens_used"),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("error", sa.Text()),
        _time("created_at", nullable=False), _time("started_at"), _time("completed_at"),
        sa.UniqueConstraint("request_id", "head_sha", "target_branch", name="uq_ai_review_commit"),
    )
    op.create_index("ix_ai_review_status", "ai_review", ["org_id", "status"])
    op.create_table(
        "ai_review_finding",
        _id(), _ref("review_id", "ai_review.id"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("file_path", sa.String(1024), nullable=False),
        sa.Column("line_start", sa.Integer(), nullable=False),
        sa.Column("line_end", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("impact", sa.Text()),
        sa.Column("recommendation", sa.Text()),
        sa.Column("suggested_code", sa.Text()),
        sa.Column("confidence", sa.String(8), nullable=False),
        sa.Column("context", sa.Text()),
    )
    op.create_index("ix_ai_review_finding_review", "ai_review_finding", ["review_id", "position"])
    op.create_table(
        "ai_review_user_state",
        _id(), _ref("user_id", "user_account.id"), _ref("review_id", "ai_review.id"),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("draft_markdown", sa.Text()),
        _time("updated_at", nullable=False),
        sa.UniqueConstraint("user_id", "review_id", name="uq_ai_review_user_state"),
    )
    op.create_index("ix_ai_review_user_state_review", "ai_review_user_state", ["review_id"])
    op.create_table(
        "ai_review_settings",
        _id(), _ref("org_id", "org.id"), _ref("repo_id", "repo.id", nullable=True),
        sa.Column("config", JSONB(), nullable=False),
        _time("enabled_at"), _time("updated_at", nullable=False),
    )
    op.create_index("uq_ai_review_settings_org", "ai_review_settings", ["org_id"], unique=True,
                    postgresql_where=sa.text("repo_id IS NULL"))
    op.create_index("uq_ai_review_settings_repo", "ai_review_settings", ["org_id", "repo_id"],
                    unique=True, postgresql_where=sa.text("repo_id IS NOT NULL"))


def downgrade() -> None:
    for table in ("ai_review_settings", "ai_review_user_state", "ai_review_finding",
                  "ai_review", "ai_review_request"):
        op.drop_table(table)
