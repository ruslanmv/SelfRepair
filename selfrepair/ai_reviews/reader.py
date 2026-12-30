"""Read-only access to pull and merge requests on GitHub and GitLab.

This is the only client AI Reviews has. It can send GET requests and nothing
else, so a review can't post, approve, merge or push. Tokens are the
organization's own (see `selfrepair.inventory.credentials`) or its GitHub App
installation's; a server-wide token is never used.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.connectors.service import ConnectorError
from selfrepair.inventory.credentials import provider_token
from selfrepair.persistence.models import Repo
from selfrepair.reviewer.credentials import first_env, github_app_from_env, gitlab_api_url
from selfrepair.reviewer.diff import parse_github_files
from selfrepair.reviewer.diff_provider import _gitlab_files, _rate_limited
from selfrepair.reviewer.schemas import DiffFile

logger = logging.getLogger(__name__)

PROVIDERS = ("github", "gitlab")
_PAGE = 50
_BOT = re.compile(r"\[bot\]$|^(project|group)_\d+_bot|(^|[-_])bot$", re.I)


@dataclass(frozen=True)
class RequestSnapshot:
    """What the provider says about a request right now."""

    number: int
    title: str
    head_sha: str
    source_branch: str
    target_branch: str
    state: str = "open"  # open, closed or merged
    draft: bool = False
    author: str | None = None
    author_is_bot: bool = False
    base_sha: str | None = None
    description: str = ""
    opened_at: datetime | None = None


class ReadError(Exception):
    """The provider refused or can't answer. The message is safe to show."""


class ReadLater(ReadError):
    """Rate limited, or a network or server problem. Worth trying again."""

    def __init__(self, message: str, wait: float = 0) -> None:
        super().__init__(message)
        self.wait = wait


class RequestReader:
    def __init__(
        self,
        provider: str,
        full_name: str,
        token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider = provider
        self._name = full_name
        self._transport = transport
        self._label = "GitHub" if provider == "github" else "GitLab"
        if provider == "github":
            self._api = f"{_github_api()}/repos/{quote(full_name)}"
            self._headers = {
                "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
            }
            if token:
                self._headers["Authorization"] = f"Bearer {token}"
        elif provider == "gitlab":
            self._api = f"{gitlab_api_url()}/api/v4/projects/{quote(full_name, safe='')}"
            self._headers = {"PRIVATE-TOKEN": token} if token else {}
        else:
            raise ReadError("AI Reviews works with GitHub and GitLab repositories.")

    async def fetch(self, number: int) -> RequestSnapshot:
        kind = "pulls" if self.provider == "github" else "merge_requests"
        return self._snapshot((await self._get(f"/{kind}/{number}")).json())

    async def list_open(self) -> tuple[list[RequestSnapshot], bool]:
        """The most recently updated open requests, and whether that is all of them."""
        if self.provider == "github":
            path = f"/pulls?state=open&sort=updated&direction=desc&per_page={_PAGE}"
        else:
            path = f"/merge_requests?state=opened&order_by=updated_at&per_page={_PAGE}"
        items = (await self._get(path)).json()
        return [self._snapshot(item) for item in items], len(items) < _PAGE

    async def diff(self, base_sha: str, head_sha: str) -> tuple[list[DiffFile], bool]:
        """Every changed file between two commits, and whether the list is cut off."""
        base, head = quote(base_sha, safe=""), quote(head_sha, safe="")
        if self.provider == "github":
            body = (await self._get(f"/compare/{base}...{head}")).json()
            files = body.get("files") or []
            return parse_github_files(files), len(files) >= 300
        body = (await self._get(f"/repository/compare?from={base}&to={head}")).json()
        files = body.get("diffs") or []
        # GitLab sends large diffs without their text.
        cut = any(f.get("too_large") or f.get("collapsed") for f in files)
        return _gitlab_files(files), bool(body.get("compare_timeout")) or cut

    async def file(self, path: str, ref: str) -> str | None:
        """A text file at one commit, or None when there isn't one to use."""
        ref = quote(ref, safe="")
        try:
            if self.provider == "github":
                res = await self._get(
                    f"/contents/{quote(path)}?ref={ref}",
                    {"Accept": "application/vnd.github.raw+json"},
                )
            else:
                res = await self._get(
                    f"/repository/files/{quote(path, safe='')}/raw?ref={ref}"
                )
        except ReadLater:
            raise
        except ReadError:
            return None
        text = res.text
        return None if len(text) > 400_000 or "\0" in text else text

    async def _get(self, path: str, headers: dict[str, str] | None = None) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=20, transport=self._transport) as client:
                res = await client.get(self._api + path, headers={**self._headers, **(headers or {})})
        except httpx.HTTPError as exc:
            raise ReadLater(f"{self._label} can't be reached right now.") from exc
        code = res.status_code
        if code == 429 or (code == 403 and _rate_limited(res)):
            wait = res.headers.get("retry-after", "")
            raise ReadLater(
                f"{self._label} is limiting requests. SelfRepair will try again.",
                float(wait) if wait.isdigit() else 0,
            )
        if code >= 500:
            raise ReadLater(f"{self._label} has a problem right now ({code}).")
        if code == 404:
            raise ReadError(
                f"{self._label} can't find this, or your access token can't read it."
            )
        if code in {401, 403}:
            raise ReadError(
                f"{self._label} refused access. Check the token under Repos, Connect repo."
            )
        if code >= 300:
            raise ReadError(f"{self._label} answered with an unexpected status ({code}).")
        return res

    def _snapshot(self, item: dict[str, Any]) -> RequestSnapshot:
        try:
            return github_snapshot(item) if self.provider == "github" else gitlab_snapshot(item)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ReadError(f"{self._label} sent an answer SelfRepair can't read.") from exc


def github_snapshot(pr: dict[str, Any]) -> RequestSnapshot:
    user = pr.get("user") or {}
    login = user.get("login")
    merged = bool(pr.get("merged") or pr.get("merged_at"))
    return RequestSnapshot(
        number=int(pr["number"]), title=str(pr.get("title") or "")[:500],
        head_sha=str(pr["head"]["sha"]), base_sha=str(pr["base"]["sha"]),
        source_branch=str(pr["head"].get("ref") or "")[:255],
        target_branch=str(pr["base"].get("ref") or "")[:255],
        state="merged" if merged else "closed" if pr.get("state") == "closed" else "open",
        draft=bool(pr.get("draft")), author=login,
        author_is_bot=user.get("type") == "Bot" or bool(_BOT.search(login or "")),
        description=str(pr.get("body") or ""), opened_at=_time(pr.get("created_at")),
    )


def gitlab_snapshot(mr: dict[str, Any]) -> RequestSnapshot:
    """From the merge request API."""
    login = (mr.get("author") or {}).get("username")
    refs = mr.get("diff_refs") or {}
    return RequestSnapshot(
        number=int(mr["iid"]), title=str(mr.get("title") or "")[:500], head_sha=str(mr["sha"]),
        base_sha=refs.get("base_sha"),
        source_branch=str(mr.get("source_branch") or "")[:255],
        target_branch=str(mr.get("target_branch") or "")[:255],
        state={"merged": "merged", "closed": "closed"}.get(str(mr.get("state")), "open"),
        draft=bool(mr.get("draft") or mr.get("work_in_progress")), author=login,
        author_is_bot=bool(_BOT.search(login or "")),
        description=str(mr.get("description") or ""), opened_at=_time(mr.get("created_at")),
    )


def gitlab_hook_snapshot(payload: dict[str, Any]) -> RequestSnapshot:
    """From a Merge Request Hook. It doesn't name the author; the review looks it up."""
    attrs = payload["object_attributes"]
    return gitlab_snapshot({**attrs, "sha": attrs["last_commit"]["id"], "author": None})


async def reader_for(session: AsyncSession, repo: Repo, github_app: Any = None) -> RequestReader:
    try:
        token = await provider_token(session, repo.org_id, repo.provider)
    except ConnectorError as exc:
        raise ReadError(exc.detail) from exc
    if token is None and repo.provider == "github" and repo.github_installation_id:
        app = github_app or github_app_from_env()
        if app is not None:
            try:
                token = await app.installation_token(repo.github_installation_id)
            except Exception:  # noqa: BLE001 - public repositories still work
                logger.warning("no installation token for repo=%s", repo.id)
            finally:
                if github_app is None:
                    await app.aclose()
    return RequestReader(repo.provider, repo.full_name, token)


# ── links ── built from our own data, never from a payload or a model ────────


def request_url(provider: str, full_name: str, number: int) -> str:
    path = f"/pull/{number}" if provider == "github" else f"/-/merge_requests/{number}"
    return f"{_web(provider)}/{quote(full_name)}{path}"


def file_url(provider: str, full_name: str, sha: str, path: str, start: int, end: int) -> str:
    blob, last = ("/blob", f"-L{end}") if provider == "github" else ("/-/blob", f"-{end}")
    lines = f"#L{start}" + (last if end > start else "")
    return f"{_web(provider)}/{quote(full_name)}{blob}/{quote(sha)}/{quote(path)}{lines}"


def _github_api() -> str:
    url = first_env("GITHUB_API_URL", "SELFREPAIR_GITHUB_API_URL") or "https://api.github.com"
    return url.rstrip("/")


def _web(provider: str) -> str:
    if provider == "gitlab":
        return gitlab_api_url()
    api = urlsplit(_github_api())
    host = "github.com" if api.netloc == "api.github.com" else api.netloc
    return f"{api.scheme}://{host}"


def _time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace(" UTC", "+00:00").replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None
