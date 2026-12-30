"""Console notifications. One row per user, so each has their own read state."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.persistence.console_models import Notification
from selfrepair.persistence.models import User


class NotificationsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def notify(
        self,
        *,
        org_id: uuid.UUID,
        kind: str,
        title: str,
        body: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
    ) -> None:
        """Tell every active user of the organization."""
        stmt = select(User.id).where(User.org_id == org_id, User.disabled_at.is_(None))
        users: list[uuid.UUID | None] = list((await self._session.execute(stmt)).scalars())
        for user_id in users or [None]:  # no accounts: local development
            self._session.add(
                Notification(
                    org_id=org_id, user_id=user_id, kind=kind, title=title[:255],
                    body=body[:1000] if body else None,
                    target_type=target_type, target_id=target_id,
                )
            )
        await self._session.flush()

    @staticmethod
    def _visible(org_id: uuid.UUID, user_id: uuid.UUID | None):
        return (
            Notification.org_id == org_id,
            or_(Notification.user_id == user_id, Notification.user_id.is_(None)),
        )

    async def list(
        self, org_id: uuid.UUID, user_id: uuid.UUID | None, *, unread: bool, limit: int
    ) -> list[Notification]:
        stmt = (
            select(Notification)
            .where(*self._visible(org_id, user_id))
            .order_by(Notification.id.desc())
            .limit(limit)
        )
        if unread:
            stmt = stmt.where(Notification.read_at.is_(None))
        return [*(await self._session.execute(stmt)).scalars()]

    async def unread_count(self, org_id: uuid.UUID, user_id: uuid.UUID | None) -> int:
        stmt = (
            select(func.count())
            .select_from(Notification)
            .where(*self._visible(org_id, user_id), Notification.read_at.is_(None))
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def mark_read(
        self, org_id: uuid.UUID, user_id: uuid.UUID | None, notification_id: int | None = None
    ) -> bool:
        """Mark one, or all when no id is given; False if that one isn't theirs."""
        where = self._visible(org_id, user_id)
        if notification_id is not None:
            where = (*where, Notification.id == notification_id)
            found = await self._session.execute(select(Notification.id).where(*where))
            if found.first() is None:
                return False
        await self._session.execute(
            update(Notification)
            .where(*where, Notification.read_at.is_(None))
            .values(read_at=datetime.now(UTC))
            .execution_options(synchronize_session=False)
        )
        return True
