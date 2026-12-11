"""Fail-closed production defaults (ecosystem mission ECO-031 hardening).

Production is any SELFREPAIR_ENV outside dev/test/local/ci, including unset.
"""
from __future__ import annotations

import importlib
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from selfrepair import runtime_mode
from selfrepair.api import deps
from selfrepair.api.v1.rpc import router as v1_router
from selfrepair.auth import cookies
from selfrepair.auth.service_key import check_service_key

ROOT = Path(__file__).resolve().parents[2]
UNKNOWN_METHOD = {"jsonrpc": "2.0", "id": 1, "method": "selfrepair.nope", "params": {}}


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SELFREPAIR_ENV", raising=False)
    monkeypatch.delenv("SELFREPAIR_API_KEY", raising=False)
    monkeypatch.delenv("SELFREPAIR_DEV_ORG_ID", raising=False)


def _request(**state):
    base = {"session_org_id": None, "session_user_id": None}
    base.update(state)
    return SimpleNamespace(state=SimpleNamespace(**base))


# ------------------------------------------------------------------ mode


@pytest.mark.parametrize("value", ["", "  ", "prod", "production", "staging", "DEVELOPMENT"])
def test_non_dev_values_are_production(monkeypatch, value) -> None:
    monkeypatch.setenv("SELFREPAIR_ENV", value)
    assert not runtime_mode.is_dev_mode()
    assert cookies.is_secure_default()


@pytest.mark.parametrize("value", ["dev", "test", "local", "ci", " DEV "])
def test_dev_values(monkeypatch, value) -> None:
    monkeypatch.setenv("SELFREPAIR_ENV", value)
    assert runtime_mode.is_dev_mode()


def test_unset_is_production(production) -> None:
    assert runtime_mode.environment() == "production"
    assert cookies.is_secure_default()


# ------------------------------------------------------------- service key


def test_service_key_fails_closed_without_key_in_production(production) -> None:
    assert check_service_key(None) == (False, "server_auth_not_configured")
    assert check_service_key("Bearer anything") == (False, "server_auth_not_configured")


def test_service_key_open_without_key_only_in_dev(monkeypatch) -> None:
    monkeypatch.setenv("SELFREPAIR_ENV", "dev")
    monkeypatch.delenv("SELFREPAIR_API_KEY", raising=False)
    assert check_service_key(None) == (True, None)


def test_service_key_validation(production, monkeypatch) -> None:
    monkeypatch.setenv("SELFREPAIR_API_KEY", "s3cret-key")
    assert check_service_key(None) == (False, "missing_authorization")
    assert check_service_key("s3cret-key") == (False, "malformed_authorization")
    assert check_service_key("Basic s3cret-key") == (False, "malformed_authorization")
    assert check_service_key("Bearer s3cret-kez") == (False, "bad_token")
    assert check_service_key("Bearer s3cret-key") == (True, None)
    assert check_service_key("bearer   s3cret-key ") == (True, None)
    monkeypatch.setenv("SELFREPAIR_ENV", "dev")  # a configured key applies in dev too
    assert check_service_key(None) == (False, "missing_authorization")


def _rpc_client() -> TestClient:
    app = FastAPI()
    app.include_router(v1_router)
    return TestClient(app)


def test_rpc_refuses_in_production_without_key(production) -> None:
    resp = _rpc_client().post("/v1/rpc", json=UNKNOWN_METHOD)
    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "unauthorized: server_auth_not_configured"


def test_rpc_with_key_in_production(production, monkeypatch) -> None:
    monkeypatch.setenv("SELFREPAIR_API_KEY", "k")
    client = _rpc_client()
    assert client.post("/v1/rpc", json=UNKNOWN_METHOD).status_code == 401
    assert client.post("/v1/rpc", json=UNKNOWN_METHOD,
                       headers={"Authorization": "Bearer wrong"}).status_code == 401
    ok = client.post("/v1/rpc", json=UNKNOWN_METHOD, headers={"Authorization": "Bearer k"})
    assert ok.status_code == 200
    assert ok.json()["error"]["code"] == -32601  # past auth, unknown method
    assert client.get("/v1/about").status_code == 200  # discovery stays public


# ------------------------------------------------------------ legacy backend


def _legacy_client() -> TestClient:
    pytest.importorskip("backend.app.main")
    from backend.app.main import app
    return TestClient(app)


def test_legacy_backend_requires_key_in_production(production, monkeypatch) -> None:
    client = _legacy_client()
    assert client.get("/health").status_code == 200
    for method, path, body in (("post", "/v1/rpc", {"method": "nope"}),
                               ("post", "/scan-repo", {"repo_url": "https://example.invalid/x"}),
                               ("post", "/repair", {"repo_url": "https://example.invalid/x"}),
                               ("post", "/validate", {"repo_url": "https://example.invalid/x"}),
                               ("post", "/repo/inference", {"repo_url": "https://example.invalid/x"}),
                               ("get", "/report/x", None)):
        resp = getattr(client, method)(path, **({"json": body} if body is not None else {}))
        assert resp.status_code == 401, path
        assert resp.headers.get("www-authenticate") == "Bearer"
    monkeypatch.setenv("SELFREPAIR_API_KEY", "k")
    authed = client.post("/v1/rpc", json={"method": "nope"}, headers={"Authorization": "Bearer k"})
    assert authed.status_code == 400  # past auth: unsupported method, nothing executed


# --------------------------------------------------------- tenancy and actor


def test_org_requires_session_in_production(production) -> None:
    with pytest.raises(HTTPException) as exc:
        deps._resolve_org(_request(), x_selfrepair_org_id=str(uuid.uuid4()))
    assert exc.value.status_code == 401


def test_session_org_wins_and_header_is_ignored_in_production(production) -> None:
    org = uuid.uuid4()
    assert deps._resolve_org(_request(session_org_id=org), x_selfrepair_org_id=str(uuid.uuid4())) == org


def test_dev_header_org_still_works(monkeypatch) -> None:
    monkeypatch.setenv("SELFREPAIR_ENV", "dev")
    org = uuid.uuid4()
    assert deps._resolve_org(_request(), x_selfrepair_org_id=str(org)) == org
    assert deps._resolve_org(_request(), x_selfrepair_org_id=None) == uuid.UUID(deps._DEFAULT_DEV_ORG_ID)


def test_actor_header_cannot_spoof_audit_in_production(production) -> None:
    user = uuid.uuid4()
    ctx = deps.request_context(_request(session_user_id=user), org_id=uuid.uuid4(),
                               x_selfrepair_actor="someone-else")
    assert ctx.actor == str(user)
    anon = deps.request_context(_request(), org_id=uuid.uuid4(), x_selfrepair_actor="someone-else")
    assert anon.actor is None


def test_actor_header_honoured_in_dev(monkeypatch) -> None:
    monkeypatch.setenv("SELFREPAIR_ENV", "dev")
    ctx = deps.request_context(_request(session_user_id=uuid.uuid4()), org_id=uuid.uuid4(),
                               x_selfrepair_actor="ci-bot")
    assert ctx.actor == "ci-bot"


# ----------------------------------------------------------- HF Space image


def test_space_image_has_no_default_admin_password() -> None:
    dockerfile = (ROOT / "deploy/huggingface/Dockerfile").read_text()
    assert "ADMIN_PASSWORD=" not in dockerfile
    main = (ROOT / "deploy/huggingface/webapp/main.py").read_text()
    assert "selfrepair2024" not in main


def test_space_does_not_seed_admin_without_password(tmp_path, monkeypatch) -> None:
    for module in ("itsdangerous", "multipart", "cryptography", "jinja2", "sqlalchemy"):
        pytest.importorskip(module)
    monkeypatch.setenv("SELFREPAIR_DB_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("SELFREPAIR_INSECURE_COOKIES", "1")
    space = ROOT / "deploy" / "huggingface"
    monkeypatch.syspath_prepend(str(space))
    for name in [m for m in sys.modules if m == "webapp" or m.startswith("webapp.")]:
        sys.modules.pop(name)
    try:
        main = importlib.import_module("webapp.main")
    except ImportError as exc:
        pytest.skip(f"Space dependencies not installed: {exc}")
    try:
        main.init_db()  # startup order: tables first, then the admin seed
        main._ensure_admin_user()
        db = main.SessionLocal()
        try:
            assert db.query(main.User).count() == 0
        finally:
            db.close()
    finally:
        for name in [m for m in sys.modules if m == "webapp" or m.startswith("webapp.")]:
            sys.modules.pop(name)
