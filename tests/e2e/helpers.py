"""Shared pieces of the end-to-end tests (run inside WSL with the QNX SDK sourced)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).parent.parent.parent
C_DIR = Path(__file__).parent / "c"
QCC_ARGS = ["qcc", "-Vgcc_ntox86_64", "-Wall"]


def qtk(*args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "qtk", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
