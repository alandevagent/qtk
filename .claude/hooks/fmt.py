"""PostToolUse hook: format and auto-fix a Python file right after Claude edits it.

Reads the hook payload from stdin. Never blocks Claude: lint problems that ruff cannot fix are
reported back on stderr with exit code 2 so Claude sees them and fixes them.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    file_path = (payload.get("tool_input") or {}).get("file_path") or ""
    if not file_path.endswith(".py"):
        return 0
    root = Path(__file__).resolve().parents[2]  # repo root, independent of hook env
    path = Path(file_path)
    if not path.exists():
        return 0
    run = ["uv", "run", "--quiet", "ruff"]
    subprocess.run([*run, "format", "--quiet", str(path)], cwd=root, check=False)
    # F401 is not auto-fixed: imports added before the code that uses them must survive.
    check = ["check", "--fix", "--unfixable", "F401", "--quiet", "--output-format", "concise"]
    result = subprocess.run(
        [*run, *check, str(path)],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        sys.stderr.write("ruff found problems it could not fix:\n" + result.stdout[-3000:])
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
