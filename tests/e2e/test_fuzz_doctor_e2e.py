"""End-to-end on a real QNX 8.0 target: qtk doctor, and qtk fuzz on examples/fuzzme.

qtk fuzz needs AFL++ built for QNX (github.com/alandevagent/aflplusplus-qnx): set QTK_AFL_FUZZ to
its target/bin/afl-fuzz and QTK_AFL_CC to its host/bin/afl-qcc, or the test skips.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.e2e.helpers import REPO, qtk

pytestmark = pytest.mark.e2e

FUZZME = REPO / "examples" / "fuzzme"


def test_doctor_on_a_ready_target() -> None:
    result = qtk("doctor", "--json", timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    checks = {c["name"]: c for c in json.loads(result.stdout)["checks"]}
    assert checks["ssh"]["status"] == "ok"
    assert checks["qnx"]["detail"].startswith("QNX 8.0")
    for name in ("disk", "dumper", "librcheck", "gdb", "addr2line"):
        assert checks[name]["status"] == "ok", checks[name]


def test_fuzz_finds_the_planted_overflow(tmp_path: Path) -> None:
    afl_fuzz, afl_cc = os.environ.get("QTK_AFL_FUZZ"), os.environ.get("QTK_AFL_CC")
    if not (afl_fuzz and afl_cc):
        pytest.skip("set QTK_AFL_FUZZ and QTK_AFL_CC to AFL++ built for QNX")
    binary = tmp_path / "fuzzme"
    env = {**os.environ, "AFL_USE_ASAN": "1", "AFL_QUIET": "1"}
    subprocess.run(
        [afl_cc, "-O1", "-g", "-fsanitize=fuzzer", "-o", str(binary), str(FUZZME / "fuzzme.c")],
        check=True,
        env=env,
    )
    out = tmp_path / "out"
    junit_file = tmp_path / "fuzz.xml"
    result = qtk(
        "fuzz", str(binary), "--seeds", str(FUZZME / "seeds"), "--time", "60",
        "-o", str(out), "--junit", str(junit_file), "--json",
        timeout=600,
    )  # fmt: skip
    assert result.returncode == 1, result.stdout + result.stderr
    data = json.loads(result.stdout)
    assert int(data["stats"]["execs_done"]) > 0 and data["crashes"]
    group = data["groups"][0]
    assert group["kind"] == "AddressSanitizer: stack-buffer-overflow WRITE"
    assert group["where"].startswith("parse (") and "fuzzme.c:" in group["where"]
    assert (out / "crashes" / group["inputs"][0]).is_file()
    assert (out / "fuzzer_stats").is_file() and (out / "queue").is_dir()
    assert "stack-buffer-overflow" in junit_file.read_text(encoding="utf-8")
