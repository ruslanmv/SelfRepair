"""stored patches, repair actions and account deactivation

Revision ID: 0010_repair_actions
Revises: 0009_agent_repair
Create Date: 2026-12-22

Additive, nullable columns only. `repair.patch` keeps the fix so it can be
validated again or published after its job ended; `repair.last_action` is the
visible outcome of that. `user_account.disabled_at` backs "Deactivate".
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_repair_actions"
down_revision: str | Sequence[str] | None = "0009_agent_repair"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("repair", sa.Column("patch", postgresql.JSONB(), nullable=True))
    op.add_column("repair", sa.Column("last_action", postgresql.JSONB(), nullable=True))
    op.add_column(
        "user_account", sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("user_account", "disabled_at")
    op.drop_column("repair", "last_action")
    op.drop_column("repair", "patch")
