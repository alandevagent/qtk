"""End-to-end tests against a real QNX 8.0 target. Run inside WSL with the SDK sourced:

    source ~/qnx800/qnxsdp-env.sh && uv run pytest -m e2e -v

The target is qtk's default (or $QTK_TARGET). Test programs are built here with qcc.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.e2e.helpers import C_DIR, QCC_ARGS, REPO, qtk

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="session")
def build(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    if shutil.which("qcc") is None:
        pytest.skip("qcc not on PATH; source qnxsdp-env.sh first")
    out = tmp_path_factory.mktemp("bin")
    sources = {
        "exit_with": "#include <stdio.h>\n#include <stdlib.h>\n"
        'int main(int c, char **v) { for (int i = 1; i < c; i++) printf("[%s]\\n", v[i]);'
        " return c > 1 ? atoi(v[1]) : 0; }\n",
        "crashy": "#include <stdio.h>\n"
        'int main(void) { volatile int *p = 0; puts("crashing"); fflush(stdout); return *p; }\n',
    }
    for name, code in sources.items():
        src = out / f"{name}.c"
        src.write_text(code, encoding="utf-8")
        subprocess.run([*QCC_ARGS, "-o", str(out / name), str(src)], check=True)
    subprocess.run(
        [*QCC_ARGS, "-o", str(out / "slog_hello"), str(C_DIR / "slog_hello.c"), "-lslog2"],
        check=True,
    )
    yield out


def test_target_check_reports_qnx() -> None:
    result = qtk("target", "check", "--json")
    assert result.returncode == 0
    assert "QNX" in json.loads(result.stdout)["uname"]


def test_run_passes_exit_code_and_args(build: Path) -> None:
    result = qtk("run", str(build / "exit_with"), "7", "two words")
    assert result.returncode == 7
    assert result.stdout.splitlines() == ["[7]", "[two words]"]


def test_run_same_binary_twice(build: Path) -> None:
    # QNX refuses to overwrite a recently-run binary; qtk removes it first.
    for _ in range(2):
        assert qtk("run", "--keep", str(build / "exit_with"), "0").returncode == 0
    qtk("shell", "rm -f /tmp/qtk/exit_with")


def test_crash_exit_code_and_core_in_bugreport(build: Path, tmp_path: Path) -> None:
    crash = qtk("run", str(build / "crashy"))
    assert crash.returncode == 128 + 11  # SIGSEGV, as reported by the target shell
    time.sleep(2)  # dumper writes the core asynchronously
    out = tmp_path / "report.zip"
    report = qtk("bugreport", "--json", "-o", str(out))
    assert report.returncode == 0, report.stderr
    data = json.loads(report.stdout)
    assert "crashy.core" in data["cores"]
    with zipfile.ZipFile(out) as zf:
        assert "cores/crashy.core" in zf.namelist()
        assert json.loads(zf.read("processes/processes.json"))


def test_push_pull_round_trip(tmp_path: Path) -> None:
    data = os.urandom(200_000)
    local = tmp_path / "blob.bin"
    local.write_bytes(data)
    remote = f"/tmp/qtk-e2e-{uuid.uuid4().hex}.bin"
    assert qtk("push", str(local), remote).returncode == 0
    back = tmp_path / "back.bin"
    assert qtk("pull", remote, str(back)).returncode == 0
    assert back.read_bytes() == data
    qtk("shell", f"rm -f {remote}")


def test_ps_finds_the_kernel_and_blocked_view() -> None:
    procs = json.loads(qtk("ps", "--json").stdout)
    assert procs[0]["pid"] == 1
    assert "procnto" in procs[0]["name"]
    assert qtk("ps", "--blocked").returncode == 0


def test_ps_fail_on_deadlock_finds_both_example_deadlocks(build: Path) -> None:
    sources = REPO / "examples" / "deadlock"
    remote = f"/tmp/qtk-e2e-dl-{uuid.uuid4().hex[:8]}"
    assert qtk("shell", f"mkdir -p {remote}").returncode == 0
    for name in ("deadlock_server", "deadlock_client", "mutex_abba"):
        subprocess.run(
            [*QCC_ARGS, "-O0", "-g", "-o", str(build / name), str(sources / f"{name}.c")],
            check=True,
        )
        assert qtk("push", str(build / name), f"{remote}/{name}").returncode == 0
    try:
        # Both end by themselves after 30 seconds.
        start = (
            f"({remote}/deadlock_server {remote}/deadlock_client 30 >/dev/null 2>&1 &);"
            f"({remote}/mutex_abba 30 >/dev/null 2>&1 &)"
        )
        assert qtk("shell", start).returncode == 0
        time.sleep(2)

        found = qtk("ps", "--fail-on-deadlock", "--json")
        assert found.returncode == 1, found.stdout + found.stderr
        cycles = [
            [(w["name"], w["state"]) for w in d["cycle"]]
            for d in json.loads(found.stdout)["deadlocks"]
            if d["certain"]
        ]
        assert [("deadlock_server", "SEND"), ("deadlock_client", "REPLY")] in cycles
        assert [("mutex_abba", "MUTEX"), ("mutex_abba", "MUTEX")] in cycles

        text = qtk("ps", "--blocked", "deadlock_").stdout
        assert "DEADLOCK: deadlock_server (" in text
        assert "mutex_abba" not in text  # left out by the name filter
    finally:
        qtk("shell", f"slay -f deadlock_server deadlock_client mutex_abba; rm -rf {remote}")
    assert qtk("ps", "--fail-on-deadlock").returncode == 0


def test_logs_follow_sees_a_new_entry(build: Path) -> None:
    tag = f"qtk-e2e-{uuid.uuid4().hex[:8]}"
    follow = subprocess.Popen(
        [sys.executable, "-m", "qtk", "logs", "-f", "--json", "-b", "qtk_test"],
        stdout=subprocess.PIPE,
        text=True,
    )
    watchdog = threading.Timer(25, follow.terminate)  # ends the read loop if nothing arrives
    watchdog.start()
    found = None
    try:
        time.sleep(3)
        assert qtk("run", str(build / "slog_hello"), tag).returncode == 0
        assert follow.stdout is not None
        for line in follow.stdout:
            entry = json.loads(line)
            if entry["message"] == tag:
                found = entry
                break
    finally:
        watchdog.cancel()
        follow.terminate()
        follow.wait(timeout=10)
    assert found is not None, "the new log entry never arrived"
    assert found["severity"] == "WARNING"
    snapshot = json.loads(qtk("logs", "--json", "--grep", tag).stdout)
    assert [e["message"] for e in snapshot] == [tag]
