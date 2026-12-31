"""One-attempt, offline maintenance intake. No queue, credentials, push or PR client."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from selfrepair.agent_repair import gitpilot, pipeline, workspace
from selfrepair.agent_repair.settings import AgentRepairSettings
from selfrepair.runtime_mode import environment

SHA = r"sha256:[a-f0-9]{64}"
VERIFIER = "isolated-stdio-oracle"


def digest(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("unapproved maintenance evidence")


@dataclass(frozen=True)
class Case:
    incident: str
    repository: str
    base_commit: str
    scope: tuple[str, ...]
    failure: str
    verifier: str
    fixture_revision: str
    case_id: str
    criteria: tuple[str, ...]
    guards: tuple[tuple[str, tuple[str, ...]], ...]

    def validate(self) -> None:
        _require(bool(re.fullmatch(SHA, self.incident)))
        _require(bool(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+", self.repository)))
        _require(bool(re.fullmatch("[a-f0-9]{40}", self.base_commit)))
        _require(self.verifier == VERIFIER and self.failure == "wrong_greeting")
        _require(type(self.scope) is tuple and 0 < len(self.scope) <= 5)
        for path in self.scope:
            _require(bool(re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)*[\w-]+\.py", path)))
        workspace.check_paths(list(self.scope), list(self.scope))
        _require(type(self.guards) is tuple and 0 < len(self.guards) <= 20)
        seen = set()
        for key, criteria in ((self.case_id, self.criteria), *self.guards):
            _require(key not in seen and bool(re.fullmatch(SHA, key)))
            seen.add(key)
            _require(type(criteria) is tuple and 0 < len(criteria) == len(set(criteria)))
            _require(all(re.fullmatch(SHA, item) for item in criteria))
        _require(bool(re.fullmatch(SHA, self.fixture_revision)))

    @property
    def binding(self) -> str:
        return digest(json.dumps(asdict(self), sort_keys=True))


@dataclass(frozen=True)
class Grant:
    binding: str
    remaining: int


@dataclass(frozen=True)
class Ports:
    # Operator-owned readers. None of these can be selected by an incident or a patch.
    grant: Callable[[Case], Grant | None]
    stopped: Callable[[Case], bool]
    observe: Callable[[Case, str | None], dict[str, Any]]
    health: Callable[[], dict[str, Any]]
    plan: Callable[[Case], dict[str, Any]]
    preview: Callable[[dict[str, Any]], Any]
    replay: Callable[[Case, str], dict[str, Any]]


def _observation(case: Case, report: dict, patch: str | None) -> str:
    # Trusted LM-010 adapter binds the isolated observation to a specific checkout.
    expected = "wrong_greeting" if patch is None else "exact_greeting"
    _require(report["binding"] == case.binding and report["patch_ref"] == patch)
    _require(report["verifier"] == case.verifier and report["environment"] == "isolated-hello")
    _require(report["isolated"] is True and report["demo"] is False)
    _require(type(report["calls"]) is int and report["calls"] == 1)
    _require(report["result"] == expected and bool(re.fullmatch(SHA, report["run_ref"])))
    return report["run_ref"]


def _verdict(case: Case, verdict: dict, patch: str, before: str, after: str) -> None:
    _require(verdict["schema"] == "langreplay.repair-verdict/v1")
    _require(verdict["evaluated"] is True and verdict["status"] == verdict["os_verdict"] == "pass")
    _require(verdict["base_commit"] == case.base_commit and verdict["patch_ref"] == patch)
    _require(verdict["fixture_revision"] == case.fixture_revision and before != after)
    _require(verdict["baseline_id"] == before and verdict["candidate_id"] == after)
    _require(verdict["case_id"] == case.case_id and verdict["criterion_ids"] == list(case.criteria))
    _require(verdict["original"] == verdict["baseline"] == "fail" and verdict["reproduced"] is True)
    _require(verdict["candidate"] == "pass" and len(verdict["guards"]) == len(case.guards))
    for guard, (key, criteria) in zip(verdict["guards"], case.guards, strict=True):
        _require(guard["case_id"] == key and guard["criterion_ids"] == list(criteria))
        _require(guard["original"] == guard["baseline"] == guard["candidate"] == "pass")
        _require(guard["unchanged"] is True and guard["reproduced"] is True)


def _candidate(case: Case, ports: Ports, allowed: Callable[[], bool]) -> str:
    _require(ports.health().get("coder_demo") is False)
    plan = gitpilot.plan_from_result(ports.plan(case))
    _require(not plan["risks"] and set(plan["files"]) == set(case.scope))
    body = pipeline._repair_body(
        {
            "evidence": {"case": {"id": case.case_id}, "failure": case.failure},
            "org_id": "maintenance-fixture", "case_id": case.case_id,
            "attempt_id": case.incident[7:], "retries": 0, "plan": plan,
            "repo_url": "https://github.com/" + case.repository, "ref": "ultimate",
            "scope": case.scope, "base_commit": case.base_commit,
        },
        AgentRepairSettings(token="", secret="", org_id=None, repos=frozenset(), max_retries=0),
    )
    body["sandbox"] = {"provider": "matrixlab", "profile": "isolated-hello", "required": True}
    _require(allowed())
    result = ports.preview(body)
    _require(result.status == "ok" and result.stubbed is False)
    _require(result.raw.get("demo") is False and result.raw.get("base_commit") == case.base_commit)
    patch = result.patch_preview
    _require(isinstance(patch, str) and 0 < len(patch.encode()) <= 65536)
    paths = workspace.check_paths(workspace.patch_paths(patch), list(case.scope))
    _require(set(paths) == set(result.changed_files) == set(case.scope))
    return patch


@dataclass(frozen=True)
class Decision:
    incident: str
    state: str
    patch_ref: str | None


class RepairGate:
    """Reserve before preview. An interrupted or uncertain attempt is never auto-retried."""

    def __init__(self, path: Path, ports: Ports):
        _require(environment() == "test")
        self.path = path
        self.ports = ports
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS intake (id TEXT PRIMARY KEY, binding TEXT, state TEXT, patch TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS pause (id INTEGER PRIMARY KEY)")

    def pause(self) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR IGNORE INTO pause VALUES (1)")
            db.execute("UPDATE intake SET state='revoked' WHERE state IN ('running','eligible')")

    def _allowed(self, case: Case) -> bool:
        if environment() != "test" or self.ports.stopped(case) is not False:
            return False
        with closing(sqlite3.connect(self.path)) as db:
            if db.execute("SELECT 1 FROM pause").fetchone():
                return False
        grant = self.ports.grant(case)
        return bool(grant and grant.binding == case.binding
                    and type(grant.remaining) is int and grant.remaining == 1)

    def review(self, case: Case) -> Decision:
        _require(environment() == "test")
        if case.failure in {"timeout", "unreachable", "rate_limit"}:
            _require(bool(re.fullmatch(SHA, case.incident)))
            return Decision(case.incident, "transient", None)
        case.validate()
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                created = db.execute(
                    "INSERT OR IGNORE INTO intake SELECT ?,?,'running',NULL WHERE NOT EXISTS (SELECT 1 FROM pause)",
                    (case.incident, case.binding),
                ).rowcount
                prior = db.execute("SELECT binding FROM intake WHERE id=?", (case.incident,)).fetchone()
                if not prior:
                    return Decision(case.incident, "paused", None)
                _require(prior[0] == case.binding)
            if created:
                state = "blocked"
                try:
                    if self._allowed(case):
                        before = _observation(case, self.ports.observe(case, None), None)
                        _require(self._allowed(case))
                        patch = _candidate(case, self.ports, lambda: self._allowed(case))
                        ref = digest(patch)
                        with db:
                            db.execute("UPDATE intake SET patch=? WHERE id=? AND state='running'", (ref, case.incident))
                        _require(self._allowed(case))
                        after = _observation(case, self.ports.observe(case, patch), ref)
                        _verdict(case, self.ports.replay(case, ref), ref, before, after)
                        if self._allowed(case):
                            state = "eligible"
                except Exception:
                    # No logs or exceptions from an adapter are safe to publish.
                    state = "blocked"
                with db:
                    db.execute("UPDATE intake SET state=? WHERE id=? AND state='running'", (state, case.incident))
            state, ref = db.execute("SELECT state, patch FROM intake WHERE id=?", (case.incident,)).fetchone()
            if state == "eligible":
                try:
                    allowed = self._allowed(case)
                except Exception:
                    allowed = False
                with db:
                    if not allowed:
                        db.execute("UPDATE intake SET state='revoked' WHERE id=?", (case.incident,))
                    state = db.execute("SELECT state FROM intake WHERE id=?", (case.incident,)).fetchone()[0]
            return Decision(case.incident, state, ref)
