"""Single source of truth for development vs production behaviour.

``SELFREPAIR_ENV`` set to ``dev``, ``test``, ``local`` or ``ci`` enables the
development conveniences (header-selected org, unauthenticated ``/v1/rpc`` when
no key is configured, non-Secure cookies). Any other value, including an unset
variable, is production: those conveniences are off and requests fail closed.
"""
from __future__ import annotations

import os

DEV_ENVS = frozenset({"dev", "test", "local", "ci"})


def environment() -> str:
    """Normalised environment name; ``production`` when unset or blank."""
    return os.getenv("SELFREPAIR_ENV", "").strip().lower() or "production"


def is_dev_mode() -> bool:
    return environment() in DEV_ENVS
