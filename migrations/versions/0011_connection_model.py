"""model chosen for a service connection

Revision ID: 0011_connection_model
Revises: 0010_repair_actions
Create Date: 2026-12-22

OllaBridge Local serves whatever models the user has, so the one SelfRepair
should ask for is saved with the connection.
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_connection_model"
down_revision: str | Sequence[str] | None = "0010_repair_actions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("service_connection", sa.Column("model", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("service_connection", "model")
