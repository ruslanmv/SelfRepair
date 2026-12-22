"""Worker job that posts a console comment on a GitHub or GitLab issue.

Uses the access token of the organization that owns the issue, never a
server-wide one, so nobody can comment as someone else.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import httpx

from selfrepair.inventory.credentials import provider_token
from selfrepair.issues.github_client import GitHubIssuesClient
from selfrepair.issues.gitlab_client import GitLabIssuesClient
from selfrepair.persistence.models import ExternalIssue, ExternalIssueAction, Repo
from selfrepair.persistence.repositories.notifications import NotificationsRepository

logger = logging.getLogger(__name__)

COMMENT_CLIENTS = {"github": GitHubIssuesClient, "gitlab": GitLabIssuesClient}


async def post_external_issue_comment(ctx: dict[str, Any], action_id: str) -> str:
    """Post one queued comment. Never posts twice."""
    async with ctx["sessionmaker"]() as session:
        action = await session.get(ExternalIssueAction, uuid.UUID(action_id))
        if action is None or action.action_status not in {"queued", "posting"}:
            return "ignored"
        issue = await session.get(ExternalIssue, action.external_issue_id)
        repo = await session.get(Repo, issue.repo_id)
        url = error = None
        if action.action_status == "posting":
            # Stopped midway: it may be there already, so don't risk a duplicate.
            error = "The worker stopped while posting. Check the issue before trying again."
        else:
            action.action_status = "posting"
            await session.commit()
            try:
                url = await _post(session, issue, repo, (action.payload or {}).get("body", ""))
            except _Refused as exc:
                error = str(exc)
            except httpx.HTTPStatusError as exc:
                error = f"{issue.provider} refused the comment ({exc.response.status_code})."
            except httpx.HTTPError:
                error = f"Lost the connection to {issue.provider}. Check the issue first."
            except Exception:
                logger.exception("posting comment %s failed", action_id)
                error = "Something went wrong. See the worker log."

        action.action_status = "failed" if error else "completed"
        action.comment_url = url or None
        if error:
            action.payload = {**(action.payload or {}), "error": error}
            await NotificationsRepository(session).notify(
                org_id=action.org_id, kind="action_needed",
                title=f"Comment not posted on #{issue.number}", body=error,
                target_type="external_issue", target_id=str(issue.id),
            )
        await session.commit()
        return action.action_status


class _Refused(Exception):
    pass


async def _post(session: Any, issue: ExternalIssue, repo: Repo, body: str) -> str:
    factory = COMMENT_CLIENTS.get(issue.provider)
    if factory is None:
        raise _Refused("Comments work for GitHub and GitLab only.")
    token = await provider_token(session, issue.org_id, issue.provider)
    if not token:
        raise _Refused(f"Connect a {issue.provider} account with write access in Repos first.")
    client = factory(token=token)
    try:
        url = await client.comment(repo.full_name, str(issue.number), body)
    finally:
        await client.aclose()
    # GitLab's notes have no web address of their own; the issue does.
    return url if issue.provider == "github" else (issue.html_url or url)
