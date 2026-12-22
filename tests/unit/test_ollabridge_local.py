"""OllaBridge Local: finding it, connecting it, and using it instead of the cloud."""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from selfrepair.connectors import ollabridge_local as local, runtime
from selfrepair.connectors.service import (
    ConnectorError,
    ConnectorState,
    validate_service_url,
)
from selfrepair.persistence.connector_models import ServiceConnection
from selfrepair.persistence.models import AuditLog
from selfrepair.reviewer.engines.llm_engine import LLMReviewEngine
from selfrepair.reviewer.schemas import EngineUnavailable

URL = "http://localhost:11435/v1"
MODELS = [
    {"id": "openwebui/big", "source": "open_webui", "source_display_name": "Team chat",
     "category": "chat", "status": "available"},
    {"id": "openwebui/draw", "source": "open_webui", "category": "preset_or_workflow"},
    {"id": "qwen2.5:7b", "source": "ollama"},
]


def gateway(*, key=None, models=MODELS, health=None):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json=health or {"status": "ok", "auth_mode": "local-trust"})
        if key and request.headers.get("authorization") != f"Bearer {key}":
            return httpx.Response(401, json={"detail": "no"})
        return httpx.Response(200, json={"data": models})

    return httpx.MockTransport(answer)


@pytest.mark.parametrize(
    "text",
    [None, "http://localhost:11435", "http://localhost:11435/v1/", "http://localhost:11435/ui"],
)
def test_the_addresses_people_copy_all_work(text):
    assert local.normalize_url(text) == URL


@pytest.mark.parametrize(
    "text",
    ["http://192.168.1.5:11435", "http://localhost.evil.example", "http://a:b@localhost:1",
     "ftp://localhost", "http://localhost:99999", "http://169.254.169.254"],
)
def test_only_this_computer_is_accepted(text):
    with pytest.raises(ConnectorError):
        local.normalize_url(text)


def test_a_public_server_does_not_offer_it(monkeypatch):
    monkeypatch.delenv("SELFREPAIR_ENV")
    with pytest.raises(ConnectorError, match="your own computer"):
        local.normalize_url(URL)
    assert local.view(None, None)["available"] is False
    with pytest.raises(ConnectorError):
        validate_service_url("http://localhost:8001")


def test_make_start_allows_only_this_computer(monkeypatch):
    # Production checks stay on; only services on this computer are allowed.
    monkeypatch.delenv("SELFREPAIR_ENV")
    monkeypatch.setenv("SELFREPAIR_LOCAL_SERVICES", "1")
    assert local.normalize_url(None) == URL
    assert validate_service_url("http://localhost:8001") == "http://localhost:8001"
    for text in ("http://192.168.1.5:8001", "http://gitpilot.example", "https://10.0.0.1"):
        with pytest.raises(ConnectorError):
            validate_service_url(text)


def test_probe_lists_chat_models_and_where_they_run():
    found = local.probe(URL, transport=gateway())
    assert found["status"] == "ok"
    assert [(m["id"], m["on_this_computer"]) for m in found["models"]] == [
        ("openwebui/big", False), ("qwen2.5:7b", True),
    ]
    assert local.pick_model(None, found["models"]) == "qwen2.5:7b"
    assert local.pick_model("openwebui/big", found["models"]) == "openwebui/big"
    with pytest.raises(ConnectorError):
        local.pick_model("gone", found["models"])
    with pytest.raises(ConnectorError, match="Pick a model"):
        local.pick_model(None, found["models"][:1])


def test_probe_explains_what_is_wrong():
    def refuse(_request):
        raise httpx.ConnectError("refused")

    stopped = local.probe(URL, transport=httpx.MockTransport(refuse))
    assert (stopped["status"], stopped["running"]) == ("error", False)
    assert local.probe(URL, transport=gateway(key="k"))["needs_key"] is True
    assert local.probe(URL, "k", transport=gateway(key="k"))["status"] == "ok"
    other = local.probe(URL, transport=gateway(health={"status": "ok"}))
    assert "Another program" in other["detail"]


@pytest.fixture
def running(monkeypatch):
    """Swap the gateway the routes talk to."""
    state = SimpleNamespace(transport=gateway())
    real = local.probe
    monkeypatch.setattr(
        local, "probe", lambda url, key="", **_kw: real(url, key, transport=state.transport)
    )
    return state


async def test_connect_test_and_disconnect(console, running):
    base = "/v1/connections/ollabridge_local"
    found = (await console.http.post(f"{base}/detect", json={})).json()
    assert found["status"] == "ok"
    assert (await console.http.post(f"{base}/test")).status_code == 409  # not connected yet

    saved = (await console.http.post(base, json={"base_url": "http://localhost:11435"})).json()
    assert (saved["display_status"], saved["model"]) == ("Connected", "qwen2.5:7b")
    listed = (await console.http.get("/v1/connections")).json()
    assert [c["provider"] for c in listed] == [
        "ollabridge_local", "ollabridge", "gitpilot", "matrixlab",
    ]
    assert listed[0]["display_status"] == "Connected"

    def stopped(_request):
        raise httpx.ConnectError("refused")

    running.transport = httpx.MockTransport(stopped)
    tested = (await console.http.post(f"{base}/test")).json()
    assert (tested["display_status"], tested["model"]) == ("Needs attention", "qwen2.5:7b")
    assert (await console.http.post(base, json={})).status_code == 409

    assert (await console.http.delete(base)).status_code == 204
    assert (await console.http.get("/v1/connections")).json()[0]["status"] == "disconnected"
    async with console.sessions() as s:
        actions = set((await s.execute(select(AuditLog.action))).scalars())
    assert actions == {"connector.save", "connector.test", "connector.disconnect"}


async def test_the_key_is_stored_encrypted_and_never_returned(console, running):
    running.transport = gateway(key="sk-local-s3cret")
    base = "/v1/connections/ollabridge_local"
    assert (await console.http.post(base, json={})).status_code == 409
    res = await console.http.post(base, json={"api_key": "sk-local-s3cret"})
    assert res.status_code == 200
    assert "s3cret" not in res.text.replace(res.json()["masked_secret"], "")
    async with console.sessions() as s:
        row = (await s.execute(select(ServiceConnection))).scalar_one()
    assert "s3cret" not in row.secret_enc


async def test_connections_can_be_saved_through_the_dev_proxy(console, running):
    # Vite forwards the browser's Origin but not its Host.
    url = "/v1/connections/ollabridge_local/detect"
    origin = {"origin": "http://localhost:3001"}
    res = await console.http.post(url, json={}, headers=origin)
    assert res.status_code == 200
    res = await console.http.post(
        url, json={}, headers={**origin, "sec-fetch-site": "cross-site"}
    )
    assert res.status_code == 403


async def test_only_admins_connect_it(console, running):
    console.who.user = console.viewer
    base = "/v1/connections/ollabridge_local"
    for path in (base, f"{base}/detect", f"{base}/test"):
        assert (await console.http.post(path, json={})).status_code == 403


# ------------------------------ using it ------------------------------


def saved(monkeypatch, status, url=URL):
    row = (ConnectorState(local.PROVIDER, url, "", status, ""), "qwen2.5:7b")
    monkeypatch.setattr(
        runtime, "_load_row", lambda provider, _org: row if provider == local.PROVIDER else None
    )


def test_a_connected_gateway_is_used_even_when_stopped(monkeypatch):
    for status in ("ok", "error"):
        saved(monkeypatch, status)
        found = runtime.resolve_local_llm("org")
        assert (found.base_url, found.model, found.token) == (URL, "qwen2.5:7b", None)
    for status in ("disconnected", "unknown"):
        saved(monkeypatch, status)
        assert runtime.resolve_local_llm("org") is None


def test_repairs_use_the_local_gateway(monkeypatch):
    from selfrepair.healing.healing_loop import _with_saved_ollabridge
    from selfrepair.settings import Settings

    monkeypatch.setenv("SELFREPAIR_ORG_ID", "org")
    monkeypatch.setenv("OLLABRIDGE_API_KEY", "cloud-key")
    saved(monkeypatch, "ok")
    settings = _with_saved_ollabridge(Settings())
    assert settings.ollabridge_enabled
    assert settings.ollabridge_base_url == URL
    assert settings.ollabridge_model == "qwen2.5:7b"
    assert settings.ollabridge_api_key is None


def test_reviews_call_the_local_gateway_without_the_cloud_key(monkeypatch):
    monkeypatch.setenv("SELFREPAIR_REVIEW_LLM_URL", "https://cloud.example/v1")
    monkeypatch.setenv("SELFREPAIR_REVIEW_MODEL", "cloud-model")
    monkeypatch.setenv("SELFREPAIR_REVIEW_FALLBACK_MODEL", "cloud-small")
    monkeypatch.setenv("OLLABRIDGE_API_KEY", "cloud-key")
    saved(monkeypatch, "ok")
    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    engine = LLMReviewEngine(
        connection=runtime.resolve_local_llm("org"), transport=httpx.MockTransport(answer)
    )
    engine._complete("hi", timeout=5)
    assert str(seen[0].url) == f"{URL}/chat/completions"
    assert "authorization" not in seen[0].headers
    assert b"qwen2.5:7b" in seen[0].content
    assert engine._fallback == ""


def test_an_unusable_local_gateway_stops_the_review(monkeypatch):
    monkeypatch.setenv("SELFREPAIR_REVIEW_LLM_URL", "https://cloud.example/v1")
    monkeypatch.setenv("SELFREPAIR_REVIEW_MODEL", "cloud-model")
    saved(monkeypatch, "ok", url="http://10.0.0.1:11435/v1")
    engine = LLMReviewEngine(connection=runtime.resolve_local_llm("org"))
    with pytest.raises(EngineUnavailable, match="this computer"):
        engine.review(None, None, None)
