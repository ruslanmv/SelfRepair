"""`scripts/free_port.py`: `make start` moves to the next free port."""

from __future__ import annotations

import importlib.util
import socket
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "free_port.py"


@pytest.fixture(scope="module")
def free_port():
    spec = importlib.util.spec_from_file_location("free_port", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _listen(host: str = "127.0.0.1", port: int = 0) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((host, port))
    sock.listen()
    return sock


def _unused_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_free_port_is_returned_unchanged(free_port):
    port = _unused_port()
    assert free_port.find_free_port(port) == port


def test_port_with_loopback_listener_is_skipped(free_port):
    # A port-forward or container on localhost must push us to the next port,
    # never be treated as free (and never be killed).
    with _listen("127.0.0.1") as busy:
        port = busy.getsockname()[1]
        assert not free_port.is_free(port)
        assert free_port.find_free_port(port) > port


def test_port_with_wildcard_listener_is_skipped(free_port):
    with _listen("0.0.0.0") as busy:
        port = busy.getsockname()[1]
        assert not free_port.is_free(port)


def test_no_free_port_in_range_raises(free_port, monkeypatch):
    monkeypatch.setattr(free_port, "is_free", lambda port: False)
    with pytest.raises(RuntimeError, match="no free TCP port"):
        free_port.find_free_port(8000, attempts=3)


def test_cli_prints_port_and_fails_cleanly(free_port, monkeypatch, capsys):
    port = _unused_port()
    assert free_port.main([str(port)]) == 0
    assert capsys.readouterr().out.strip() == str(port)

    monkeypatch.setattr(free_port, "is_free", lambda port: False)
    assert free_port.main(["8000", "--attempts", "2"]) == 1
    assert "no free TCP port" in capsys.readouterr().err
