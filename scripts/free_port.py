#!/usr/bin/env python3
"""Print the first free TCP port at or above a starting port.

`make start` uses this so the API and the Vite dev server move to the next
free port when their default one is taken (another project's stack, a
`kubectl port-forward`, a container), instead of killing whatever holds it.

A port counts as taken when it cannot be bound the way uvicorn and Vite bind
it, or when something on localhost already accepts connections there. The
second check also catches listeners owned by other users (Docker's proxy,
root services) that `lsof` cannot see.

Runs on the system Python too (3.8+), so `make start-frontend` works without
the backend virtualenv.

Usage: free_port.py START [--attempts N]
"""

from __future__ import annotations

import argparse
import socket
import sys

DEFAULT_ATTEMPTS = 50


def _can_bind(family: int, host: str, port: int) -> bool:
    try:
        sock = socket.socket(family, socket.SOCK_STREAM)
    except OSError:
        # Address family not available here (e.g. IPv6 disabled): nothing
        # can listen on it, so it does not make the port busy.
        return True
    with sock:
        # Same option uvicorn and Node set, so a port that only has
        # connections in TIME_WAIT still counts as free.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _accepts(family: int, host: str, port: int) -> bool:
    try:
        sock = socket.socket(family, socket.SOCK_STREAM)
    except OSError:
        return False
    with sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def is_free(port: int) -> bool:
    """True when nothing listens on ``port`` and it can be bound."""
    if not _can_bind(socket.AF_INET, "0.0.0.0", port):
        return False
    if socket.has_ipv6 and not _can_bind(socket.AF_INET6, "::", port):
        return False
    if _accepts(socket.AF_INET, "127.0.0.1", port):
        return False
    if socket.has_ipv6 and _accepts(socket.AF_INET6, "::1", port):
        return False
    return True


def find_free_port(start: int, attempts: int = DEFAULT_ATTEMPTS) -> int:
    """Return the first free port in ``[start, start + attempts)``."""
    for port in range(start, min(start + attempts, 65536)):
        if is_free(port):
            return port
    raise RuntimeError(f"no free TCP port in {start}-{start + attempts - 1}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("start", type=int, help="first port to try")
    parser.add_argument(
        "--attempts",
        type=int,
        default=DEFAULT_ATTEMPTS,
        help=f"how many ports to try (default {DEFAULT_ATTEMPTS})",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.start <= 65535:
        parser.error("start must be between 1 and 65535")
    try:
        print(find_free_port(args.start, args.attempts))
    except RuntimeError as exc:
        print(f"free_port: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
