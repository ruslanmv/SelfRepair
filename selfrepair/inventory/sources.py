"""Where repositories come from: cloud providers and folders on this server.

Used by the console's "Connect repo" wizard and by the worker when it clones.
Cloud repositories are checked with ``git ls-remote``, so what is accepted here
is exactly what the worker can clone later.

Local folders are off unless ``SELFREPAIR_LOCAL_REPO_ROOTS`` lists the
directories that may be browsed (separated like ``PATH``); ``make start`` sets
it. SelfRepair only ever reads a local repository: jobs work on a clone.
"""
from __future__ import annotations

import base64
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

LOCAL = "local"
HOSTS = {
    "github": "github.com",
    "gitlab": "gitlab.com",
    "huggingface": "huggingface.co",
}
LABELS = {"github": "GitHub", "gitlab": "GitLab", "huggingface": "Hugging Face"}
_TOKEN_USER = {"github": "x-access-token", "gitlab": "oauth2", "huggingface": "user"}
_HF_KINDS = ("spaces", "datasets")

_SEGMENT = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_.-]*", re.ASCII)
_GIT_TIMEOUT = 25
_MAX_NAME = 255
_PER_PAGE = 100
_MAX_PAGES = 3
_MAX_ENTRIES = 500
_SKIP_DIRS = frozenset({"node_modules", "__pycache__", "venv"})


class SourceError(Exception):
    """A problem the user can act on; the message is shown in the console."""


@dataclass(frozen=True)
class RemoteRepo:
    full_name: str
    private: bool = False
    archived: bool = False
    description: str | None = None
    language: str | None = None
    updated_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ------------------------------- references -------------------------------


def _segments_ok(parts: list[str]) -> bool:
    return bool(parts) and all(
        _SEGMENT.fullmatch(p) and p not in {".", ".."} for p in parts
    )


def parse_reference(provider: str, text: str) -> tuple[str, str]:
    """Read an owner, ``owner/name`` or URL as ``(kind, value)``.

    ``kind`` is ``"repo"`` or ``"owner"``.
    """
    if provider not in HOSTS:
        raise SourceError(f"Unknown provider: {provider}")
    host, label = HOSTS[provider], LABELS[provider]
    ref = text.strip()
    ssh = re.fullmatch(r"(?:ssh://)?git@([^:/]+)[:/](.+)", ref)
    if ssh:
        found, ref = ssh.group(1), ssh.group(2)
    elif "://" in ref:
        found, _, ref = ref.split("://", 1)[1].partition("/")
        found = found.rsplit("@", 1)[-1]
    elif ref.lower().startswith((f"{host}/", f"www.{host}/")):
        found, _, ref = ref.partition("/")
    else:
        found = host
    if found.lower().removeprefix("www.") != host:
        raise SourceError(f"That address isn't on {host}. Choose the matching provider.")
    ref = ref.split("?", 1)[0].split("#", 1)[0].split("/-/", 1)[0].strip("/")
    parts = [p for p in ref.split("/") if p]
    if provider == "github":
        parts = parts[:2]  # drop /tree/main, /pulls, ...
    elif provider == "huggingface":
        parts = parts[: 3 if parts and parts[0] in _HF_KINDS else 2]
    if parts:
        parts[-1] = parts[-1].removesuffix(".git")
    if not _segments_ok(parts) or parts in ([k] for k in _HF_KINDS):
        raise SourceError(f"Enter a {label} account, owner/name, or repository URL.")
    if provider == "huggingface" and parts[0] in _HF_KINDS and len(parts) == 2:
        raise SourceError("Enter the full address, for example spaces/owner/name.")
    return ("owner" if len(parts) == 1 else "repo"), "/".join(parts)


# ----------------------------------- git -----------------------------------


def git_access(
    provider: str, full_name: str, token: str | None = None
) -> tuple[str, dict[str, str]]:
    """Clone URL plus the environment git needs to read it.

    The token travels in the environment, never in the URL or arguments, so it
    can't end up in ``.git/config``, a process list or an error message.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if provider == LOCAL:
        return resolve_local(full_name).as_uri(), env
    if provider not in HOSTS:
        raise SourceError(f"Unknown provider: {provider}")
    base = f"https://{HOSTS[provider]}/"
    suffix = "" if provider == "huggingface" else ".git"
    if token:
        cred = base64.b64encode(f"{_TOKEN_USER[provider]}:{token}".encode()).decode()
        env |= {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.{base}.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {cred}",
        }
    return f"{base}{full_name}{suffix}", env


def read_head(provider: str, full_name: str, token: str | None = None) -> tuple[str, str]:
    """Default branch and its commit. Raises SourceError when it can't be read."""
    url, env = git_access(provider, full_name, token)
    try:
        done = subprocess.run(
            ["git", "ls-remote", "--symref", "--", url, "HEAD"],
            capture_output=True, text=True, timeout=_GIT_TIMEOUT, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise SourceError("The repository took too long to answer. Try again.") from exc
    if done.returncode != 0:
        if provider == LOCAL:
            if "dubious ownership" in done.stderr:
                raise SourceError("Git refuses this folder: another user owns it.")
            raise SourceError("Git can't read this folder.")
        hint = "" if token else f" If it's private, connect your {LABELS[provider]} account first."
        raise SourceError(f"Not found, or no access.{hint}")
    branch = re.search(r"^ref: refs/heads/(\S+)\s+HEAD$", done.stdout, re.M)
    sha = re.search(r"^([0-9a-f]{40,64})\s+HEAD$", done.stdout, re.M)
    if sha is None:
        raise SourceError("This repository has no commits yet.")
    if branch is None:
        raise SourceError("No branch is checked out here. Switch to a branch first.")
    return branch.group(1), sha.group(1)


# ------------------------------ local folders ------------------------------


def local_roots() -> list[Path]:
    raw = os.getenv("SELFREPAIR_LOCAL_REPO_ROOTS", "")
    roots = [Path(p).resolve() for p in raw.split(os.pathsep) if p.strip()]
    return list(dict.fromkeys(r for r in roots if r.is_dir()))


def resolve_local(text: str) -> Path:
    """Real path of an allowed folder; symlinks can't lead outside the roots."""
    roots = local_roots()
    if not roots:
        raise SourceError("Local folders are turned off on this server.")
    value = text.strip().strip('"')
    windows = re.match(r"([A-Za-z]):[\\/]", value)
    if windows and os.name == "posix":  # C:\work\app pasted while running in WSL
        value = f"/mnt/{windows.group(1).lower()}/" + value[3:].replace("\\", "/")
    try:
        path = Path(value).expanduser().resolve()
        allowed = path.is_absolute() and any(path.is_relative_to(r) for r in roots)
        if allowed and path.is_dir():
            return path
    except (OSError, RuntimeError, ValueError):
        allowed = True
    if not allowed:
        raise SourceError("That folder is outside the locations SelfRepair may read.")
    raise SourceError("Folder not found.")


def _is_repo(path: Path) -> bool:
    try:
        return (path / ".git").exists()
    except OSError:
        return False


def browse_local(text: str | None) -> dict[str, Any]:
    """Folders inside ``text``, or the allowed locations when it is empty."""
    roots = local_roots()
    if not roots:
        raise SourceError("Local folders are turned off on this server.")
    if not (text or "").strip():
        if len(roots) > 1:
            return {
                "path": None,
                "parent": None,
                "is_repo": False,
                "entries": [
                    {"name": str(r), "path": str(r), "is_repo": _is_repo(r)} for r in roots
                ],
            }
        text = str(roots[0])
    path = resolve_local(text or "")
    entries = []
    try:
        with os.scandir(path) as found:
            for item in found:
                if item.name.startswith(".") or item.name in _SKIP_DIRS:
                    continue
                try:
                    if not item.is_dir():
                        continue
                    child = resolve_local(item.path)
                except (OSError, SourceError):
                    continue
                entries.append(
                    {"name": item.name, "path": str(child), "is_repo": _is_repo(child)}
                )
    except OSError as exc:
        raise SourceError("SelfRepair isn't allowed to read that folder.") from exc
    entries.sort(key=lambda e: (not e["is_repo"], e["name"].lower()))
    if path not in roots:
        parent: str | None = str(path.parent)
    else:
        parent = "" if len(roots) > 1 else None
    return {
        "path": str(path),
        "parent": parent,
        "is_repo": _is_repo(path),
        "entries": entries[:_MAX_ENTRIES],
    }


def check_local(text: str) -> str:
    """Canonical name (the real path) of a local Git repository."""
    path = resolve_local(text)
    if not _is_repo(path):
        raise SourceError("This folder isn't a Git repository.")
    if len(str(path)) > _MAX_NAME:
        raise SourceError("The folder path is too long.")
    return str(path)


# ------------------------------- provider APIs -------------------------------


class ProviderClient:
    """Lists an account's repositories. One instance per request."""

    def __init__(
        self,
        provider: str,
        token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._provider = provider
        self._token = token
        base = {
            "github": "https://api.github.com",
            "gitlab": "https://gitlab.com/api/v4",
            "huggingface": "https://huggingface.co/api",
        }[provider]
        headers = {"User-Agent": "SelfRepair"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._http = httpx.AsyncClient(
            base_url=base, headers=headers, timeout=20, transport=transport
        )

    async def __aenter__(self) -> ProviderClient:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self._http.aclose()

    async def _get(self, path: str, **params: Any) -> Any:
        """Parsed JSON, or None on 404."""
        label = LABELS[self._provider]
        try:
            res = await self._http.get(path, params=params)
        except httpx.HTTPError as exc:
            raise SourceError(f"Can't reach {label}. Check the connection and retry.") from exc
        if res.status_code == 404:
            return None
        if res.status_code == 401:
            raise SourceError(f"{label} rejected the access token.")
        if res.status_code in {403, 429}:
            hint = "" if self._token else " Connecting an account raises the limit."
            raise SourceError(f"{label} is limiting requests right now.{hint}")
        if res.status_code >= 400:
            raise SourceError(f"{label} answered with an error ({res.status_code}).")
        return res.json()

    async def _pages(self, path: str, **params: Any) -> tuple[list[dict[str, Any]] | None, bool]:
        rows: list[dict[str, Any]] = []
        for page in range(1, _MAX_PAGES + 1):
            batch = await self._get(path, per_page=_PER_PAGE, page=page, **params)
            if batch is None:
                return None, False
            rows += batch
            if len(batch) < _PER_PAGE:
                return rows, False
        return rows, True

    async def login(self) -> str:
        """Account the token belongs to."""
        path, key = {
            "github": ("/user", "login"),
            "gitlab": ("/user", "username"),
            "huggingface": ("/whoami-v2", "name"),
        }[self._provider]
        who = await self._get(path)
        if not who or not who.get(key):
            raise SourceError(f"{LABELS[self._provider]} rejected the access token.")
        return str(who[key])

    async def list(self, owner: str | None) -> tuple[list[RemoteRepo], bool]:
        """Repositories of ``owner``, or of the connected account; and whether cut."""
        if owner is None and not self._token:
            raise SourceError("Enter an account name or a repository URL.")
        rows, more = await getattr(self, f"_list_{self._provider}")(owner)
        if rows is None:
            raise SourceError(f"No {LABELS[self._provider]} account named “{owner}”.")
        rows.sort(key=lambda r: r.updated_at or "", reverse=True)
        return rows, more

    async def _list_github(self, owner: str | None) -> tuple[list[RemoteRepo] | None, bool]:
        if owner is not None:
            account = await self._get(f"/users/{owner}")
            if account is None:
                return None, False
            if account.get("type") == "Organization":
                path, params = f"/orgs/{owner}/repos", {"type": "all"}
            elif self._token and (await self.login()).lower() == owner.lower():
                path, params = "/user/repos", {"affiliation": "owner"}
            else:
                path, params = f"/users/{owner}/repos", {}
        else:
            path, params = "/user/repos", {}
        rows, more = await self._pages(path, sort="pushed", **params)
        if rows is None:
            return None, False
        return [
            RemoteRepo(
                full_name=r["full_name"],
                private=bool(r.get("private")),
                archived=bool(r.get("archived")),
                description=r.get("description"),
                language=r.get("language"),
                updated_at=r.get("pushed_at"),
            )
            for r in rows
        ], more

    async def _list_gitlab(self, owner: str | None) -> tuple[list[RemoteRepo] | None, bool]:
        order = {"order_by": "last_activity_at"}
        if owner is None:
            rows, more = await self._pages("/projects", membership="true", **order)
        else:
            name = quote(owner, safe="")
            rows, more = await self._pages(
                f"/groups/{name}/projects", include_subgroups="true", **order
            )
            if rows is None:
                rows, more = await self._pages(f"/users/{name}/projects", **order)
        if rows is None:
            return None, False
        return [
            RemoteRepo(
                full_name=r["path_with_namespace"],
                private=r.get("visibility", "public") != "public",
                archived=bool(r.get("archived")),
                description=r.get("description"),
                updated_at=r.get("last_activity_at"),
            )
            for r in rows
        ], more

    async def _list_huggingface(self, owner: str | None) -> tuple[list[RemoteRepo] | None, bool]:
        author = owner or await self.login()
        out: list[RemoteRepo] = []
        more = False
        for kind, prefix, label in (
            ("spaces", "spaces/", "Space"),
            ("models", "", "Model"),
            ("datasets", "datasets/", "Dataset"),
        ):
            rows = await self._get(f"/{kind}", author=author, limit=_PER_PAGE, full="true") or []
            more = more or len(rows) == _PER_PAGE
            out += [
                RemoteRepo(
                    full_name=prefix + r["id"],
                    private=bool(r.get("private")),
                    language=label,
                    updated_at=r.get("lastModified"),
                )
                for r in rows
            ]
        # The API answers an empty list for unknown authors.
        return (out or None), more
