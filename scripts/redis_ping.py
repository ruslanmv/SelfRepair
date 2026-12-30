#!/usr/bin/env python3
"""Exit 0 when a Redis server answers PING on 127.0.0.1:PORT, else 1.

`make start-deps` uses this to check that SelfRepair's containers are really
reachable through their published ports. A TCP connect alone is not enough:
Docker's port proxy accepts the connection even when the container behind it
cannot be reached (for example when a VPN routes the container's subnet).

Runs on the system Python too (3.8+). Usage: redis_ping.py PORT [--timeout S]
"""

from __future__ import annotations

import argparse
import socket
import sys


def ping(port: int, timeout: float = 3.0, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(b"PING\r\n")
            reply = sock.recv(64)
    except OSError:
        return False
    # +PONG, or -NOAUTH from a password-protected server: either way Redis
    # itself answered, so the network path works.
    return reply.startswith((b"+PONG", b"-NOAUTH"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("port", type=int)
    parser.add_argument("--timeout", type=float, default=3.0)
    args = parser.parse_args(argv)
    return 0 if ping(args.port, args.timeout) else 1


if __name__ == "__main__":
    sys.exit(main())
