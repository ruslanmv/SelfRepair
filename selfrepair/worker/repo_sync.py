"""`sync_repo`: refresh the branch and latest commit of connected repositories."""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from selfrepair.inventory.credentials import provider_token
from selfrepair.inventory.sources import SourceError, read_head
from selfrepair.persistence.repositories import ReposRepository

logger = logging.getLogger(__name__)


async def sync_repo(ctx: dict[str, Any], org_id: str, repo_id: str | None = None) -> str:
    """Sync one repository, or every active one of the organization."""
    org = uuid.UUID(org_id)
    async with ctx["sessionmaker"]() as session:
        repos = ReposRepository(session)
        if repo_id:
            repo = await repos.get_for_org(uuid.UUID(repo_id), org)
            rows = [repo] if repo else []
        else:
            rows = await repos.list_active_for_org(org)
        synced = 0
        for repo in rows:
            try:
                token = await provider_token(session, org, repo.provider)
                repo.default_branch, repo.last_seen_sha = await asyncio.to_thread(
                    read_head, repo.provider, repo.full_name, token
                )
                synced += 1
            except SourceError as exc:
                logger.warning("sync skipped repo=%s: %s", repo.id, exc)
        await session.commit()
    return f"synced {synced}/{len(rows)}"
