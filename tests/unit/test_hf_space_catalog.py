"""Ecosystem catalog feed on the Space app: PUT /v1/catalog and GET /v1/repos."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

SPACE = Path(__file__).resolve().parents[2] / "deploy" / "huggingface"
TOKEN = "catalog-test-token"
SHA = "a" * 40


@pytest.fixture()
def space(tmp_path, monkeypatch):
    for module in ("itsdangerous", "multipart", "cryptography", "jinja2", "sqlalchemy"):
        pytest.importorskip(module)
    monkeypatch.setenv("SELFREPAIR_DB_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD", "space-test-pass")
    monkeypatch.setenv("SELFREPAIR_INSECURE_COOKIES", "1")
    monkeypatch.setenv("SELFREPAIR_INGEST_TOKENS", json.dumps({TOKEN: "ecosystem", "other-token": "matrix-maintainer"}))
    monkeypatch.delenv("SELFREPAIR_INGEST_TOKEN", raising=False)
    monkeypatch.delenv("SELFREPAIR_CATALOG_CLIENTS", raising=False)
    monkeypatch.delenv("SELFREPAIR_CATALOG_ALLOW_PRIVATE", raising=False)
    monkeypatch.syspath_prepend(str(SPACE))
    for name in [m for m in sys.modules if m == "webapp" or m.startswith("webapp.")]:
        sys.modules.pop(name)
    try:
        main = importlib.import_module("webapp.main")
    except ImportError as exc:
        pytest.skip(f"Space dependencies not installed: {exc}")
    from fastapi.testclient import TestClient

    with TestClient(main.app) as client:
        yield client
    for name in [m for m in sys.modules if m == "webapp" or m.startswith("webapp.")]:
        sys.modules.pop(name)


def record(rid, name, visibility="public", **extra):
    base = {"schema_version": 1, "repository_id": rid, "full_name": name, "visibility": visibility,
            "access_state": "accessible", "observed_at": "2026-12-11T00:00:00Z",
            "description": "desc of " + name, "language": "Python", "default_branch": "main",
            "commit_sha": SHA, "archived": False,
            "capabilities": [{"name": "mcp-server", "status": "verified", "evidence_ids": []}],
            "evidence": [], "dependencies": []}
    base.update(extra)
    return base


def feed(*records, commit=SHA):
    return {"feed_version": 1, "generated_at": "2026-12-11T12:00:00Z",
            "source": {"repository": "ruslanmv/ecosystem", "commit": commit, "index_version": "1"},
            "scope": {"owners": ["ruslanmv"], "include_private": False}, "records": list(records)}


def put(client, body, token=TOKEN):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.put("/v1/catalog", json=body, headers=headers)


def login(client):
    assert client.post("/v1/auth/login", json={"username": "admin", "password": "space-test-pass"}).status_code == 200


def test_catalog_write_requires_the_ecosystem_service_token(space):
    body = feed(record("1", "ruslanmv/ollabridge"))
    assert put(space, body, token=None).status_code == 401
    assert put(space, body, token="wrong").status_code == 401
    assert put(space, body, token="other-token").status_code == 403  # another ingest client
    login(space)
    assert space.put("/v1/catalog", json=body).status_code == 403  # a console session cannot write
    assert put(space, body).status_code == 200


def test_repos_reads_the_feed_and_requires_login(space):
    assert space.get("/v1/repos").status_code == 401
    ok = put(space, feed(record("1", "ruslanmv/ollabridge"), record("2", "agent-matrix/matrix-hub")))
    assert ok.json()["accepted"] == 2 and ok.json()["source_commit"] == SHA
    login(space)
    data = space.get("/v1/repos").json()
    assert [r["full_name"] for r in data["items"]] == ["agent-matrix/matrix-hub", "ruslanmv/ollabridge"]
    assert data["total"] == 2 and data["next_cursor"] is None
    row = data["items"][1]
    assert row["id"] == "1" and row["provider"] == "github" and row["last_seen_sha"] == SHA
    assert row["capabilities"][0]["name"] == "mcp-server" and row["source"] == "ecosystem-catalog"
    assert space.get("/v1/repos", params={"q": "matrix"}).json()["total"] == 1
    assert put(space, feed(record("9", "agent-matrix/.github"))).status_code == 200  # dot names exist
    put(space, feed(record("1", "ruslanmv/ollabridge"), record("2", "agent-matrix/matrix-hub")))
    page = space.get("/v1/repos", params={"limit": 1}).json()
    assert page["count"] == 1 and page["next_cursor"] == "1"
    assert space.get("/v1/repos/1/summary").json()["full_name"] == "ruslanmv/ollabridge"
    assert space.get("/v1/repos/999").status_code == 404
    status = space.get("/v1/catalog/status").json()
    assert status["count"] == 2 and status["accepts_private"] is False


def test_feed_replaces_the_previous_snapshot(space):
    put(space, feed(record("1", "ruslanmv/ollabridge"), record("2", "ruslanmv/gitpilot")))
    put(space, feed(record("2", "ruslanmv/gitpilot")))
    login(space)
    assert [r["id"] for r in space.get("/v1/repos").json()["items"]] == ["2"]


def test_private_records_are_refused_without_naming_them(space, monkeypatch):
    put(space, feed(record("1", "ruslanmv/ollabridge")))
    refused = put(space, feed(record("1", "ruslanmv/ollabridge"), record("3", "ruslanmv/secret-plan", "private")))
    assert refused.status_code == 422
    assert "secret-plan" not in refused.text and "1 non-public" in refused.text
    login(space)
    assert space.get("/v1/repos").json()["total"] == 1  # nothing replaced on refusal
    monkeypatch.setenv("SELFREPAIR_CATALOG_ALLOW_PRIVATE", "1")
    assert put(space, feed(record("3", "ruslanmv/secret-plan", "private"))).status_code == 200


@pytest.mark.parametrize("body,status", [
    ({"feed_version": 2, "records": []}, 422),
    ({"feed_version": 1, "records": {}}, 422),
    (feed({"repository_id": "1"}), 422),
    (feed(record("1", "../../etc")), 422),
    (feed(record("1", "a/..")), 422),
    (feed(record("1", "a/b"), record("1", "a/c")), 422),
    (feed(record("1", "a/b", commit_sha="nothex")), 422),
    (feed(record("1", "a/b"), commit="zz"), 422),
])
def test_invalid_feeds_are_refused(space, body, status):
    assert put(space, body).status_code == status


def test_oversized_feed_is_refused(space):
    huge = feed(*[record(str(i), f"o/r{i}") for i in range(5001)])
    assert put(space, huge).status_code == 413


def test_health_comes_from_each_repositorys_latest_job_however_many_others_exist(space):
    from datetime import datetime, timedelta

    from webapp.database import Job, SessionLocal

    put(space, feed(record("1", "ruslanmv/ollabridge"), record("2", "ruslanmv/gitpilot")))
    old = datetime(2026, 1, 1)
    db = SessionLocal()
    try:
        db.add(Job(repo_url="https://github.com/ruslanmv/ollabridge.git", status="done",
                   health_score=91, created_at=old))
        db.add(Job(repo_url="https://github.com/ruslanmv/ollabridge", status="done",
                   health_score=40, created_at=old - timedelta(days=1)))
        db.add_all(Job(repo_url=f"https://github.com/other/r{i}", status="done", health_score=10,
                       created_at=old + timedelta(minutes=i + 1)) for i in range(2100))
        db.add(Job(repo_url="https://github.com/ruslanmv/ollabridge_x", status="done",
                   health_score=5, created_at=old + timedelta(days=9)))  # LIKE wildcard look-alike
        db.commit()
    finally:
        db.close()
    login(space)
    rows = {r["full_name"]: r for r in space.get("/v1/repos").json()["items"]}
    assert rows["ruslanmv/ollabridge"]["health_score"] == 91
    assert rows["ruslanmv/ollabridge"]["last_job_at"].startswith("2026-01-01")
    assert rows["ruslanmv/gitpilot"]["health_score"] is None
    assert space.get("/v1/repos/1").json()["health_score"] == 91
