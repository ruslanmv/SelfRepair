"""Git helpers shared by the ECO-024 demo fixtures and tests."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()



def run_tests_at(bare: Path, ref: str, into: Path) -> subprocess.CompletedProcess:
    """Check out ``ref`` from the bare repository and run its tests: proof of 'fails before, passes after'."""
    if into.exists():
        shutil.rmtree(into)
    git(bare.parent, "clone", "-q", str(bare), str(into))
    git(into, "checkout", "-q", ref)
    return subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=into, capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
