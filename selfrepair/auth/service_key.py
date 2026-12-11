"""Static service bearer key for machine endpoints that execute repository code.

``SELFREPAIR_API_KEY`` must be presented as ``Authorization: Bearer <key>``.
Without a configured key the endpoints are open only in development mode
(see ``selfrepair.runtime_mode``); production fails closed.
"""
from __future__ import annotations

import hmac
import os

from fastapi import Header, HTTPException, status

from selfrepair.runtime_mode import is_dev_mode

API_KEY_ENV = "SELFREPAIR_API_KEY"


def check_service_key(authorization: str | None) -> tuple[bool, str | None]:
    """Return (ok, reason); reasons never echo the presented token."""
    expected = os.getenv(API_KEY_ENV)
    if not expected:
        return (True, None) if is_dev_mode() else (False, "server_auth_not_configured")
    if not authorization:
        return False, "missing_authorization"
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False, "malformed_authorization"
    if not hmac.compare_digest(parts[1].strip().encode("utf-8"), expected.encode("utf-8")):
        return False, "bad_token"
    return True, None


def require_service_key(authorization: str | None = Header(default=None)) -> None:
    """FastAPI dependency form of :func:`check_service_key`."""
    ok, reason = check_service_key(authorization)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"unauthorized: {reason}",
            headers={"WWW-Authenticate": "Bearer"},
        )
