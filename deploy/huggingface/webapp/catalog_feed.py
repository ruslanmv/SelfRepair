"""Ecosystem catalog feed: validation, storage and SPA views.

Contract: ruslanmv/ecosystem connectors/selfrepair-catalog-feed.md. The
ecosystem repository owns repository intelligence; SelfRepair keeps a
read-only mirror of the latest accepted feed instead of a second inventory.

Safety defaults:
  * Only a service ingest token mapped to an allowed client may write
    (``SELFREPAIR_CATALOG_CLIENTS``, default ``ecosystem``).
  * Records that are not public are refused unless
    ``SELFREPAIR_CATALOG_ALLOW_PRIVATE=1`` (only for a private deployment).
  * Bounded sizes; refusals never echo repository names.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any

FEED_VERSION = 1
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_RECORDS = 5000
# GitHub repository names may start with a dot (".github"); "." and ".." are not names.
FULL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,99}/(?!\.\.?\Z)[A-Za-z0-9_.-]{1,100}\Z")
REPO_ID = re.compile(r"[A-Za-z0-9:_-]{1,64}\Z")
SHA = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")
VISIBILITIES = {"public", "private", "internal", "unknown"}
REQUIRED = ("schema_version", "repository_id", "full_name", "visibility", "access_state",
            "observed_at", "capabilities", "evidence")


class FeedError(ValueError):
    """A refusal whose message is safe to return (no repository names)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def allowed_clients() -> set[str]:
    raw = os.environ.get("SELFREPAIR_CATALOG_CLIENTS", "ecosystem")
    return {c.strip() for c in raw.split(",") if c.strip()}


def private_allowed() -> bool:
    return os.environ.get("SELFREPAIR_CATALOG_ALLOW_PRIVATE", "").strip() == "1"


def _text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise FeedError(422, "invalid record field type")
    return value[:limit]


def validate_feed(body: Any) -> dict[str, Any]:
    """Return the normalized feed or raise FeedError. Checks the whole feed first."""
    if not isinstance(body, dict) or body.get("feed_version") != FEED_VERSION:
        raise FeedError(422, "unsupported feed_version")
    records = body.get("records")
    if not isinstance(records, list):
        raise FeedError(422, "records must be a list")
    if len(records) > MAX_RECORDS:
        raise FeedError(413, "too many records")
    source = body.get("source") if isinstance(body.get("source"), dict) else {}
    source_commit = source.get("commit")
    if source_commit is not None and not (isinstance(source_commit, str)
                                          and SHA.fullmatch(source_commit)):
        raise FeedError(422, "invalid source commit")
    generated_at = _text(body.get("generated_at"), 40)
    seen: set[str] = set()
    rows = []
    not_public = 0
    for record in records:
        if not isinstance(record, dict) or any(k not in record for k in REQUIRED):
            raise FeedError(422, "record missing required fields")
        if record.get("schema_version") != 1:
            raise FeedError(422, "unsupported record schema_version")
        rid = str(record["repository_id"])
        name = record["full_name"]
        if not REPO_ID.fullmatch(rid) or not isinstance(name, str) or not FULL_NAME.fullmatch(name):
            raise FeedError(422, "invalid repository identity")
        if rid in seen:
            raise FeedError(422, "duplicate repository_id")
        seen.add(rid)
        visibility = record["visibility"]
        if visibility not in VISIBILITIES:
            raise FeedError(422, "invalid visibility")
        if visibility != "public":
            not_public += 1
        commit = record.get("commit_sha")
        if commit is not None and (not isinstance(commit, str) or not SHA.fullmatch(commit)):
            raise FeedError(422, "invalid commit_sha")
        if not isinstance(record["capabilities"], list) or not isinstance(record["evidence"], list):
            raise FeedError(422, "invalid record lists")
        archived = record.get("archived")
        rows.append({
            "repository_id": rid,
            "full_name": name,
            "owner": name.split("/")[0],
            "visibility": visibility,
            "description": _text(record.get("description"), 2000),
            "language": _text(record.get("language"), 80),
            "default_branch": _text(record.get("default_branch"), 200),
            "commit_sha": commit,
            "archived": archived if isinstance(archived, bool) else None,
            "record_json": json.dumps(record, sort_keys=True, separators=(",", ":")),
        })
    if not_public and not private_allowed():
        raise FeedError(422, "feed contains %d non-public records; this deployment "
                        "accepts public records only" % not_public)
    return {"generated_at": generated_at, "source_commit": source_commit, "rows": rows}


def replace_catalog(db, model, feed: dict[str, Any], client_id: str) -> int:
    """Replace the mirror with the feed in one transaction."""
    now = datetime.now(timezone.utc)
    db.query(model).delete(synchronize_session=False)
    for row in feed["rows"]:
        db.add(model(**row, feed_generated_at=feed["generated_at"],
                     source_commit=feed["source_commit"], ingested_at=now, ingested_by=client_id))
    db.commit()
    return len(feed["rows"])


def repo_view(row, jobs_by_name: dict[str, Any] | None = None) -> dict[str, Any]:
    """The shape the SPA Repos and RepoDetail surfaces read, plus catalog fields."""
    job = (jobs_by_name or {}).get(row.full_name.casefold())
    record = json.loads(row.record_json)
    return {
        "id": row.repository_id,
        "full_name": row.full_name,
        "provider": "github",
        "visibility": row.visibility,
        "description": row.description,
        "language": row.language,
        "default_branch": row.default_branch,
        "last_seen_sha": row.commit_sha,
        "archived": row.archived,
        "health_score": getattr(job, "health_score", None),
        "open_findings": 0,
        "repair_count": 0,
        "last_job_at": job.created_at.isoformat() if job is not None and job.created_at else None,
        "capabilities": record.get("capabilities", []),
        "dependencies": record.get("dependencies", []),
        "stale": record.get("stale"),
        "source": "ecosystem-catalog",
    }
