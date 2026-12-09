"""Coverage end to end on a real QNX 8.0 target, using examples/ringbuf.

Shows the CI gate: the quick test subset falls below the threshold and fails; the full suite,
accumulated on top, passes.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.e2e.helpers import qtk

pytestmark = pytest.mark.e2e

RINGBUF = Path(__file__).resolve().parents[2] / "examples" / "ringbuf"


@pytest.fixture(scope="module")
def build(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("qcc") is None:
        pytest.skip("qcc not on PATH; source qnxsdp-env.sh first")
    out = tmp_path_factory.mktemp("ringbuf-build")
    subprocess.run(
        ["make", "-s", "-C", str(RINGBUF), "COVERAGE=1", f"BUILD={out}"],
        check=True,
    )
    return out


def report(build: Path, *extra: str) -> tuple[int, dict[str, object]]:
    result = qtk(
        "cov",
        "report",
        "--json",
        "--build-dir",
        str(build),
        "--root",
        str(RINGBUF),
        "--exclude",
        ".*test_.*",  # gcovr matches from the current directory, so anchor loosely
        *extra,
    )
    return result.returncode, json.loads(result.stdout)


def test_coverage_gate_on_qnx(build: Path, tmp_path: Path) -> None:
    binary = str(build / "test_ringbuf")

    quick = qtk("cov", "run", "--reset", binary, "--quick")
    assert quick.returncode == 0, quick.stderr
    assert "2 .gcda file(s) updated" in quick.stderr
    code, data = report(build, "--fail-under", "90")
    assert code == 1
    assert data["passed"] is False
    lines_total = data["lines_total"]
    assert isinstance(lines_total, int) and lines_total < 100  # ringbuf.c only, test excluded
    low = data["line_percent"]
    assert isinstance(low, float) and low < 90

    full = qtk("cov", "run", binary)
    assert full.returncode == 0, full.stderr
    html = tmp_path / "html"
    code, data = report(build, "--fail-under", "90", "--html", str(html))
    assert code == 0
    assert data["passed"] is True
    assert isinstance(data["line_percent"], float) and data["line_percent"] > low
    assert (html / "index.html").is_file()


def test_missing_build_dir_is_a_user_error(build: Path) -> None:
    missing = qtk("cov", "run", "--build-dir", "/nonexistent", str(build / "test_ringbuf"))
    assert missing.returncode == 1
    assert missing.stderr.startswith("qtk: error: no such directory")
