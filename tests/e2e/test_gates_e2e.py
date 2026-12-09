"""End-to-end on a real QNX 8.0 target: test, backtrace, bugreport --binary, memcheck, forward.

GoogleTest/Catch2/CppUTest cases need scripts/fetch-test-frameworks.sh to have run (they skip
if not).
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from tests.e2e.helpers import C_DIR, QCC_ARGS, REPO, qtk

pytestmark = pytest.mark.e2e

CACHE = Path(os.environ.get("QTK_CACHE", Path.home() / ".cache" / "qtk"))
GTEST = CACHE / "googletest"
CATCH2 = CACHE / "catch2" / "single_include"
CPPUTEST = CACHE / "cpputest" / "qnx-gcc_ntox86_64"


@pytest.fixture(scope="module")
def bins(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("qcc") is None:
        pytest.skip("qcc not on PATH; source qnxsdp-env.sh first")
    out = tmp_path_factory.mktemp("gates")
    buggy = REPO / "examples" / "buggy"
    subprocess.run(
        [*QCC_ARGS, "-O0", "-g", "-o", str(out / "crashy"), str(buggy / "crashy.c")], check=True
    )
    subprocess.run([*QCC_ARGS, "-g", "-o", str(out / "hang"), str(C_DIR / "hang.c")], check=True)
    subprocess.run(
        [*QCC_ARGS, "-O0", "-g", "-o", str(out / "leaky"), str(buggy / "leaky.c")], check=True
    )
    qpp = ["q++", "-Vgcc_ntox86_64", "-std=gnu++17", "-g"]
    if (GTEST / "qnx-gcc_ntox86_64" / "libgtest_main.a").exists():
        subprocess.run(
            [
                *qpp,
                f"-I{GTEST}/googletest/include",
                "-o",
                str(out / "gtest_mixed"),
                str(C_DIR / "gtest_mixed.cpp"),
                f"-L{GTEST}/qnx-gcc_ntox86_64",
                "-lgtest_main",
                "-lgtest",
                "-lregex",
            ],
            check=True,
        )
    if CATCH2.exists():
        subprocess.run(
            [
                *qpp,
                "-O1",
                f"-I{CATCH2}",
                "-o",
                str(out / "catch2_mixed"),
                str(C_DIR / "catch2_mixed.cpp"),
            ],
            check=True,
        )
    if (CPPUTEST / "lib" / "libCppUTest.a").exists():
        subprocess.run(
            [
                *qpp,
                f"-I{CPPUTEST}/include",
                "-o",
                str(out / "cpputest_mixed"),
                str(C_DIR / "cpputest_mixed.cpp"),
                f"-L{CPPUTEST}/lib",
                "-lCppUTest",
            ],
            check=True,
        )
    return out


def test_test_reports_crash_hang_and_frameworks(bins: Path, tmp_path: Path) -> None:
    programs = [bins / "crashy", bins / "hang"]
    frameworks = ("gtest_mixed", "catch2_mixed", "cpputest_mixed")
    programs += [bins / n for n in frameworks if (bins / n).exists()]
    junit = tmp_path / "junit.xml"
    started = time.monotonic()
    result = qtk("test", "--json", "--timeout", "3", "--junit", str(junit), *map(str, programs))
    assert result.returncode == 1, result.stderr
    assert time.monotonic() - started < 60
    data = json.loads(result.stdout)
    by_name = {b["binary"]: b for b in data["binaries"]}

    crash = by_name["crashy"]
    assert crash["signal"] == "SIGSEGV"
    assert "parse_header" in crash["backtrace"] and "crashy.c:8" in crash["backtrace"]
    assert by_name["hang"]["timed_out"]
    assert json.loads(qtk("ps", "--json", "hang").stdout) == []  # killed on the target too

    if "gtest_mixed" in by_name:
        statuses = [c["status"] for c in by_name["gtest_mixed"]["cases"]]
        assert statuses == ["passed", "failed", "skipped"]
    if "catch2_mixed" in by_name:
        assert [c["status"] for c in by_name["catch2_mixed"]["cases"]] == ["passed", "failed"]
    if "cpputest_mixed" in by_name:
        cpputest = by_name["cpputest_mixed"]
        assert cpputest["framework"] == "cpputest"  # auto-detected
        assert sorted(c["status"] for c in cpputest["cases"]) == ["failed", "passed", "skipped"]
        assert cpputest["notes"] == []  # every listed (-ln) test is in the JUnit files
    assert junit.read_text(encoding="utf-8").startswith("<?xml")
    leftovers = qtk("shell", "ls /tmp/qtk").stdout.split()
    assert not [d for d in leftovers if d.startswith("r-")]  # staging folders removed


def test_bugreport_and_backtrace_symbolise_a_core(bins: Path, tmp_path: Path) -> None:
    assert qtk("run", str(bins / "crashy")).returncode == 128 + 11
    time.sleep(2)  # dumper writes the core asynchronously
    out = tmp_path / "report.zip"
    report = qtk("bugreport", "--json", "-o", str(out), "--binary", str(bins / "crashy"))
    assert report.returncode == 0, report.stderr
    assert "crashy.core" in json.loads(report.stdout)["backtraces"]
    with zipfile.ZipFile(out) as zf:
        assert "parse_header" in zf.read("cores/crashy.core.backtrace.txt").decode()
        core = tmp_path / "crashy.core"
        core.write_bytes(zf.read("cores/crashy.core"))
    bt = qtk("backtrace", str(core), str(bins / "crashy"))
    assert bt.returncode == 0, bt.stderr
    assert "#2" in bt.stdout and "main" in bt.stdout


def test_memcheck_finds_the_leak_with_its_stack(bins: Path) -> None:
    result = qtk("memcheck", "--json", "--fail-on-leak", str(bins / "leaky"))
    assert result.returncode == 1, result.stderr
    data = json.loads(result.stdout)
    assert (data["leaks"], data["leaked_bytes"]) == (1, 32)
    top = data["sites"][0]["stack"][0]
    assert top["function"] == "make_label" and top["location"].endswith("leaky.c:9")


def test_forward_reaches_the_target_ssh_server() -> None:
    with socket.socket() as probe:  # a free local port
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    tunnel = subprocess.Popen([sys.executable, "-m", "qtk", "forward", str(port), "22"])
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
                    assert conn.recv(64).startswith(b"SSH-2.0-")
                    break
            except ConnectionRefusedError:
                assert time.monotonic() < deadline, "tunnel never opened"
                time.sleep(0.5)
    finally:
        tunnel.send_signal(signal.SIGINT)
        assert tunnel.wait(timeout=10) == 0


@pytest.fixture(scope="module")
def san_build(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("qcc") is None:
        pytest.skip("qcc not on PATH; source qnxsdp-env.sh first")
    out = tmp_path_factory.mktemp("san")
    buggy = REPO / "examples" / "buggy"
    subprocess.run(["make", "-s", "-C", str(buggy), "SAN=1", f"BUILD={out}"], check=True)
    return out


@pytest.mark.parametrize(
    ("mode", "kind", "function"),
    [
        ("uaf", "heap-use-after-free", "read_after_free"),
        ("overflow", "heap-buffer-overflow", "write_past_end"),
        ("signed", "signed integer overflow", "add_one"),
    ],
)
def test_sanitize_reports_with_source_lines(
    san_build: Path, mode: str, kind: str, function: str
) -> None:
    result = qtk("sanitize", "--json", str(san_build / "overflow"), "--", mode)
    assert result.returncode == 1, result.stderr
    [finding] = json.loads(result.stdout)["findings"]
    assert finding["kind"].startswith(kind)
    assert finding["stack"][0].startswith(function) and "overflow.c:" in finding["stack"][0]


def test_sanitize_clean_run_passes(san_build: Path) -> None:
    assert qtk("sanitize", str(san_build / "overflow"), "--", "ok").returncode == 0
