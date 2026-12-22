"""Per-organization access tokens for cloud providers.

Stored encrypted in ``service_connection``. Only the owning organization's
token is ever used for its repositories; server-wide tokens from the
environment are not, so one tenant can't read another's private code.
"""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.connectors.service import decrypt
from selfrepair.persistence.connector_models import ServiceConnection


async def get_connection(
    session: AsyncSession, org_id: uuid.UUID, provider: str
) -> ServiceConnection | None:
    return (
        await session.execute(
            select(ServiceConnection).where(
                ServiceConnection.org_id == org_id,
                ServiceConnection.provider == provider,
            )
        )
    ).scalar_one_or_none()


async def provider_token(
    session: AsyncSession, org_id: uuid.UUID, provider: str
) -> str | None:
    row = await get_connection(session, org_id, provider)
    return (decrypt(row.secret_enc) or None) if row and row.secret_enc else None
