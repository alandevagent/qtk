"""sdk, cores, junit and device staging: the pieces qtk test/memcheck/sanitize build on."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from qtk import cores, device, junit, sdk
from qtk.errors import QtkError
from qtk.transport import RunResult
from tests.unit.fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
GDB_BT = (FIXTURES / "gdb_bt_crashy.txt").read_text(encoding="utf-8")  # ntox86_64-gdb, QNX core


def elf(path: Path, machine: int) -> Path:
    path.write_bytes(b"\x7fELF" + b"\x02\x01\x01" + b"\x00" * 11 + machine.to_bytes(2, "little"))
    return path


# -- sdk ----------------------------------------------------------------------------------


def test_tool_name_follows_the_binary_architecture(tmp_path: Path) -> None:
    assert sdk.tool_name("gdb", elf(tmp_path / "x", 62)) == "ntox86_64-gdb"
    assert sdk.tool_name("gdb", elf(tmp_path / "a", 183)) == "ntoaarch64-gdb"
    assert sdk.tool_name("gdb") == "ntox86_64-gdb"


def test_tool_name_rejects_non_qnx_binaries(tmp_path: Path) -> None:
    script = tmp_path / "s"
    script.write_text("#!/bin/sh\n")
    with pytest.raises(QtkError, match="not an ELF"):
        sdk.tool_name("gdb", script)
    with pytest.raises(QtkError, match="ELF machine 40"):
        sdk.tool_name("gdb", elf(tmp_path / "arm32", 40))


def test_find_tool_and_target_lib_use_the_sdk_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host_bin = tmp_path / "host" / "usr" / "bin"
    host_bin.mkdir(parents=True)
    (host_bin / "ntox86_64-gdb").write_text("")
    lib = tmp_path / "target" / "x86_64" / "lib"
    lib.mkdir(parents=True)
    (lib / "libasan.so.8.0.0").write_text("")
    monkeypatch.setenv("QNX_HOST", str(tmp_path / "host"))
    monkeypatch.setenv("QNX_TARGET", str(tmp_path / "target"))
    monkeypatch.setenv("PATH", "")
    assert sdk.find_tool("ntox86_64-gdb") == str(host_bin / "ntox86_64-gdb")
    assert sdk.target_lib("libasan.so.8.0.0") == (lib / "libasan.so.8.0.0").resolve()
    with pytest.raises(QtkError, match=r"cannot find ntox86_64-addr2line; .* or pass --x"):
        sdk.find_tool("ntox86_64-addr2line", option="--x")
    with pytest.raises(QtkError, match="cannot find libubsan"):
        sdk.target_lib("libubsan.so.1")


# -- cores --------------------------------------------------------------------------------


def test_parse_backtrace_real_gdb_output() -> None:
    assert cores.parse_backtrace(GDB_BT).splitlines() == [
        "Program terminated with signal SIGSEGV, Segmentation fault.",
        "#0  0x0000002724ff67cd in parse_header (packet=0x0) at crashy.c:8",
        "#1  0x0000002724ff67f2 in handle_packet (packet=0x0) at crashy.c:12",
        "#2  0x0000002724ff684e in main (argc=1, argv=0x34a8f4fbb8) at crashy.c:20",
    ]
    assert cores.parse_backtrace("No symbol table is loaded.\n") == ""


def test_backtrace_runs_gdb_safely(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QNX_TARGET", raising=False)
    seen: list[list[str]] = []

    def fake_gdb(args: list[str]) -> subprocess.CompletedProcess[str]:
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, GDB_BT, "")

    binary = elf(tmp_path / "crashy", 62)
    text = cores.backtrace(tmp_path / "crashy.core", binary, gdb="python", runner=fake_gdb)
    assert "parse_header" in text
    assert seen[0][1:5] == ["-nx", "-batch", "-iex", "set auto-load off"]
    assert seen[0][-2:] == [str(binary), str(tmp_path / "crashy.core")]


def test_backtrace_failure_is_a_user_error(tmp_path: Path) -> None:
    def broken(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 1, "", "crashy.core: not in executable format")

    with pytest.raises(QtkError, match="not in executable format"):
        cores.backtrace(
            tmp_path / "crashy.core", elf(tmp_path / "c", 62), gdb="python", runner=broken
        )


def test_fresh_core_waits_for_a_stable_size() -> None:
    sizes = iter(
        ["", "-rw-r-----  1 0 30 4096 2026-12-09 13:02 app.core\n"]
        + ["-rw-r-----  1 0 30 8192 2026-12-09 13:02 app.core\n"] * 5
    )
    fake = FakeTransport(responder=lambda _c: RunResult(0, next(sizes)))
    core = cores.fresh_core(
        fake, "/data/var/dumper", "/tmp/qtk/r-1/app", "/tmp/qtk/r-1/.stamp", interval=0
    )
    assert core == "/data/var/dumper/app.core"
    assert "! [ /tmp/qtk/r-1/.stamp -nt /data/var/dumper/app.core ]" in fake.calls[0][1]
    assert len(fake.calls) == 4  # missing, 4096, 8192, 8192 again -> stable


def test_fresh_core_gives_up_and_refuses_odd_names() -> None:
    fake = FakeTransport(responder=lambda _c: RunResult(1))
    assert cores.fresh_core(fake, "/d", "app", "/s", attempts=3, interval=0) is None
    assert cores.fresh_core(fake, "/d", "-oProxy", "/s", attempts=3, interval=0) is None
    assert len(fake.calls) == 3


# -- junit --------------------------------------------------------------------------------


def test_junit_round_trip(tmp_path: Path) -> None:
    cases = [
        junit.Case("ringbuf", "wraps", "passed", 0.5),
        junit.Case("ringbuf", "resize", "failed", 0.1, "expected 3", "test.c:40\x1b[31m red\x00"),
        junit.Case("crashy", "crashy", "error", 0.0, "SIGSEGV", "#0 parse_header"),
        junit.Case("crashy", "slow", "skipped"),
    ]
    out = tmp_path / "out" / "results.xml"
    junit.write(out, cases)
    text = out.read_text(encoding="utf-8")
    assert '<testsuites name="qtk" tests="4" failures="1" errors="1" skipped="1"' in text
    back = junit.parse(text, default_suite="x")
    assert [(c.suite, c.name, c.status) for c in back] == [
        (c.suite, c.name, c.status) for c in cases
    ]
    assert back[1].detail == "test.c:40 red"  # colour escape and NUL removed


@pytest.mark.parametrize(
    "text",
    [
        '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><testsuites/>',
        "<testsuites><testcase",
    ],
)
def test_junit_refuses_hostile_or_broken_reports(text: str) -> None:
    with pytest.raises(QtkError, match=r"DOCTYPE|not valid XML"):
        junit.parse(text, default_suite="x")


def test_junit_text_is_cut() -> None:
    cut = junit.xml_safe("a" * 100 + "b" * 100, limit=40)
    assert cut.startswith("a" * 20) and cut.endswith("b" * 20) and "cut by qtk" in cut


# -- device staging and target-side timeouts -------------------------------------------------


def test_run_command_with_target_timeout_and_prefix() -> None:
    options = device.RunOptions(
        args=["uaf"], env={"ASAN_OPTIONS": "exitcode=86"}, target_timeout=30, prefix=("on", "-ad")
    )
    line = device.build_run_command("/tmp/qtk/r-1/prog", options)
    # The environment reaches the program only, not `timeout` or `on`.
    assert "&& timeout -k 5 30 on -ad env ASAN_OPTIONS=exitcode=86 /tmp/qtk/r-1/prog uaf;" in line
    assert device.seconds_arg(1e6) == "1000000" and device.seconds_arg(2.5) == "2.5"


def test_staging_creates_a_stamped_folder_and_removes_it() -> None:
    fake = FakeTransport()
    with device.staging(fake) as remote_dir:
        assert remote_dir.startswith("/tmp/qtk/r-")
    assert fake.calls[0][1] == f"mkdir -p {remote_dir} && : > {remote_dir}/.stamp"
    assert fake.calls[-1][1] == f"rm -rf {remote_dir}"


def test_staging_cleans_up_after_errors_unless_kept() -> None:
    fake = FakeTransport()
    with pytest.raises(RuntimeError), device.staging(fake):
        raise RuntimeError("boom")
    assert fake.calls[-1][1].startswith("rm -rf /tmp/qtk/r-")
    kept = FakeTransport()
    with device.staging(kept, keep=True):
        pass
    assert not any(c[1].startswith("rm -rf") for c in kept.calls)
