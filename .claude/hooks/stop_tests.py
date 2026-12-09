"""Stop hook: run the fast unit tests when Claude finishes a turn that changed Python code.

Exit 2 sends the failure tail back to Claude so it keeps working until tests pass.
Skips when nothing under src/ or tests/ changed, and never loops (stop_hook_active).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def changed_python(root: Path) -> bool:
    out = subprocess.run(
        ["git", "status", "--porcelain", "--", "src", "tests"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return any(line.strip().endswith(".py") for line in out.splitlines())


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        payload = {}
    if payload.get("stop_hook_active"):
        return 0
    root = Path(__file__).resolve().parents[2]  # repo root, independent of hook env
    if not (root / "tests").is_dir() or not changed_python(root):
        return 0
    result = subprocess.run(
        ["uv", "run", "--quiet", "pytest", "-q", "-x", "-m", "not e2e", "-p", "no:cacheprovider"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 5):  # 5 = no tests collected
        sys.stderr.write("Unit tests are failing:\n" + (result.stdout + result.stderr)[-4000:])
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
