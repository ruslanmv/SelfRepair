"""Draft pull requests on GitHub and draft merge requests on GitLab.

Draft only. If one is already open for the branch it is reused, so running
again after an interruption doesn't open a second one.
"""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)


class PublishError(RuntimeError):
    """Publishing failed; the message is safe to show in the console."""


def open_draft(
    provider: str,
    full_name: str,
    token: str,
    *,
    head: str,
    base: str,
    title: str,
    body: str,
    reviewers: tuple[str, ...] = (),
    transport: httpx.BaseTransport | None = None,
) -> str:
    """URL of the draft for branch ``head``."""
    api = {"github": "https://api.github.com", "gitlab": "https://gitlab.com/api/v4"}
    if provider not in api:
        raise PublishError("Publishing works for GitHub and GitLab only.")
    with httpx.Client(
        base_url=api[provider],
        headers={"Authorization": f"Bearer {token}", "User-Agent": "SelfRepair"},
        timeout=30,
        transport=transport,
    ) as http:
        if provider == "gitlab":
            return _gitlab(http, full_name, head, base, title, body)
        return _github(http, full_name, head, base, title, body, reviewers)


def _call(http: httpx.Client, method: str, path: str, **kwargs: Any) -> Any:
    try:
        res = http.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        raise PublishError("Can't reach the Git provider. Try again.") from exc
    if res.is_success:
        return res.json()
    if res.status_code in {401, 403, 404}:
        raise PublishError(
            "The access token may not open pull requests on this repository. "
            "Reconnect the account with write access."
        )
    try:
        data = res.json()
        details = [e.get("message") for e in data.get("errors") or [] if isinstance(e, dict)]
        reason = "; ".join(filter(None, [str(data.get("message") or ""), *details]))
    except (ValueError, AttributeError):
        reason = ""
    raise PublishError(f"The PR was refused ({res.status_code}). {reason}".strip()[:500])


def _github(
    http: httpx.Client, name: str, head: str, base: str, title: str, body: str,
    reviewers: tuple[str, ...],
) -> str:
    path = f"/repos/{name}/pulls"
    owner = name.split("/")[0]
    found = _call(http, "GET", path, params={"head": f"{owner}:{head}", "state": "open"})
    if found:
        return found[0]["html_url"]
    pr = _call(
        http, "POST", path,
        json={"title": title, "body": body, "head": head, "base": base, "draft": True},
    )
    if not pr.get("draft"):
        raise PublishError(f"GitHub opened {pr['html_url']} but not as a draft. Check it.")
    logins = [r.lstrip("@") for r in reviewers if r.startswith("@")]
    if logins:
        try:
            _call(
                http, "POST", f"{path}/{pr['number']}/requested_reviewers",
                json={
                    "reviewers": [r for r in logins if "/" not in r],
                    "team_reviewers": [r.split("/")[1] for r in logins if "/" in r],
                },
            )
        except PublishError:
            logger.warning("could not request CODEOWNERS reviewers on %s", pr["html_url"])
    return pr["html_url"]


def _gitlab(http: httpx.Client, name: str, head: str, base: str, title: str, body: str) -> str:
    path = f"/projects/{quote(name, safe='')}/merge_requests"
    found = _call(http, "GET", path, params={"source_branch": head, "state": "opened"})
    if found:
        return found[0]["web_url"]
    mr = _call(
        http, "POST", path,
        json={
            "title": f"Draft: {title}", "description": body,
            "source_branch": head, "target_branch": base,
        },
    )
    return mr["web_url"]
