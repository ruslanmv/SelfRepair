"""OllaBridge Local: the OllaBridge gateway running on this computer.

Its own connector next to OllaBridge Cloud. While it is connected, SelfRepair's
AI calls go to it and never fall back to the cloud: when it is stopped the call
fails and says so, rather than sending code somewhere the user didn't choose.

The address must be this computer's own (loopback), which is only accepted with
``SELFREPAIR_LOCAL_SERVICES=1`` (set by ``make start``) or in the dev modes. On a
public server it would be the server's own network.
"""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit

import httpx

from selfrepair.connectors.service import ConnectorError, ConnectorState, public_view
from selfrepair.runtime_mode import is_dev_mode

PROVIDER = "ollabridge_local"
LABEL = "OllaBridge Local"
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def available() -> bool:
    return is_dev_mode() or os.getenv("SELFREPAIR_LOCAL_SERVICES") == "1"


def default_url() -> str:
    return os.getenv("OLLABRIDGE_LOCAL_URL", "").strip() or "http://localhost:11435/v1"


def normalize_url(raw: str | None) -> str:
    """The gateway's ``/v1`` address; anything not on this computer is refused."""
    if not available():
        raise ConnectorError(
            422, "OllaBridge Local works only when SelfRepair runs on your own computer."
        )
    url = (raw or default_url()).strip().rstrip("/")
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises on a bad port
    except ValueError as exc:
        raise ConnectorError(422, "Enter an address like http://localhost:11435.") from exc
    if (
        parts.scheme not in {"http", "https"}
        or parts.hostname not in _LOOPBACK
        or parts.username is not None
        or parts.query
        or parts.fragment
    ):
        raise ConnectorError(
            422, "Enter this computer's address, like http://localhost:11435."
        )
    # The dashboard's address is what people copy.
    root = f"{parts.scheme}://{parts.netloc}{parts.path.removesuffix('/ui')}".rstrip("/")
    return root if root.endswith("/v1") else f"{root}/v1"


def probe(
    url: str,
    api_key: str = "",
    *,
    timeout: float = 5,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Status of the gateway and the models it can chat with."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        with httpx.Client(timeout=timeout, trust_env=False, transport=transport) as http:
            health = http.get(f"{url.removesuffix('/v1')}/health")
            # Another program may be on this port: only OllaBridge says these.
            info = health.json() if health.is_success else None
            if not isinstance(info, dict) or "auth_mode" not in info:
                return _result("error", "Another program answers at this address.")
            res = http.get(f"{url}/models", headers=headers)
            if res.status_code in {401, 403}:
                return _result(
                    "error",
                    "OllaBridge is running but wants an API key. It prints one when it starts.",
                    needs_key=True,
                )
            res.raise_for_status()
            models = [m for item in res.json()["data"] if (m := _model(item))]
    except httpx.TransportError:
        return _result("error", "OllaBridge isn't running at this address.", running=False)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return _result("error", "OllaBridge answered, but its model list can't be read.")
    if not models:
        return _result("error", "OllaBridge is running but has no chat model yet.")
    return _result("ok", f"Running on this computer, {len(models)} models.", models=models)


def _result(status: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {
        "status": status, "detail": detail, "running": True, "needs_key": False,
        "models": [], **extra,
    }


def _model(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict) or not item.get("id"):
        return None
    if item.get("category") not in {None, "chat"} or item.get("status") not in {
        None, "available",
    }:
        return None
    # OllaBridge can also pass requests on to other services.
    return {
        "id": str(item["id"]),
        "on_this_computer": item.get("source") == "ollama",
        "source": str(item.get("source_display_name") or item.get("source") or "other"),
    }


def pick_model(wanted: str | None, models: list[dict[str, Any]]) -> str:
    """The wanted model, else the first that runs on this computer.

    Never picks one that sends code elsewhere: that has to be a person's choice.
    """
    if wanted:
        if wanted not in {m["id"] for m in models}:
            raise ConnectorError(422, f"OllaBridge doesn't have the model {wanted}. Pick another.")
        return wanted
    for model in models:
        if model["on_this_computer"]:
            return model["id"]
    raise ConnectorError(422, "Pick a model.")


def view(state: ConnectorState | None, model: str | None) -> dict[str, Any]:
    """Like the other connectors' view; no key is needed to be connected."""
    connected = state is not None and state.status == "ok"
    shown = {
        **public_view(PROVIDER, state),
        "label": LABEL,
        "default_url": default_url(),
        "model": model,
        "available": available(),
        "access_verified": connected,
    }
    shown["base_url"] = shown["base_url"] or default_url()
    if connected:
        shown["display_status"] = "Connected"
    return shown
