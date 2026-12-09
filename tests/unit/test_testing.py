"""qtk test: frameworks, crashes, hangs and the merged JUnit report, against a fake target.

The framework reports are real: written by GoogleTest, Catch2 and CppUTest programs on the
QNX 8.0 VM.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from qtk import junit, testing
from qtk.cli import main
from qtk.errors import QtkError
from qtk.target import Target, TargetStore
from qtk.transport import RunResult
from tests.unit.fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
DUMPER = "   4100 /system/bin/dumper -d /data/var/dumper\n"
CORE_LS = "-rw-r-----  1 0 30 81920 2026-12-09 13:02 {name}.core\n"


def program(tmp_path: Path, name: str, marker: bytes = b"") -> Path:
    path = tmp_path / name
    path.write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + b">\x00" + marker)
    return path


def fake_target(exit_codes: dict[str, int], reports: dict[str, str] | None = None) -> FakeTransport:
    """A target where each program exits with its code; reports maps program -> fixture XML."""
    reports = reports or {}

    def responder(cmd: str) -> RunResult:
        if cmd == "pidin arg":
            return RunResult(0, DUMPER)
        if "timeout -k 5" in cmd:
            name = next(n for n in exit_codes if f"/{n} " in cmd + " ")
            return RunResult(exit_codes[name], f"{name} output\n")
        if " -nt " in cmd:
            name = cmd.split("/data/var/dumper/")[1].split(".core")[0]
            return RunResult(0, CORE_LS.format(name=name))
        return RunResult(0)

    def on_pull(remote: str, local: Path) -> None:
        if remote.endswith(".core"):
            local.write_bytes(b"core")
            return
        for name, fixture in reports.items():
            if remote.endswith(testing.REPORT) and any(
                f"/{name} " in c[1] + " " and remote.rsplit("/", 1)[0] in c[1]
                for c in fake.calls
                if c[0] == "run"
            ):
                shutil.copy(FIXTURES / fixture, local)
                return
        raise QtkError(f"scp: {remote}: No such file or directory")

    fake = FakeTransport(responder=responder, on_pull=on_pull)
    return fake


def fake_backtrace(core: Path, binary: Path) -> str:
    return f"Program terminated with signal SIGSEGV\n#0  parse_header () at {binary.name}.c:8"


def test_detect_frameworks(tmp_path: Path) -> None:
    assert testing.detect(program(tmp_path, "g", b"--gtest_output=xml")) == "gtest"
    assert testing.detect(program(tmp_path, "c", b"--reporter\x00junit")) == "catch2"
    assert testing.detect(program(tmp_path, "u", b"CppUTest\x00junit")) == "cpputest"
    assert testing.detect(program(tmp_path, "p")) == "plain"


def test_googletest_report_is_read(tmp_path: Path) -> None:
    binary = program(tmp_path, "gtest_mixed", b"gtest_output")
    fake = fake_target({"gtest_mixed": 1}, {"gtest_mixed": "gtest_mixed.xml"})
    [result] = testing.run_tests(fake, [binary], testing.TestOptions(), backtracer=fake_backtrace)
    run_cmd = next(c[1] for c in fake.calls if "timeout -k 5" in c[1])
    assert "--gtest_output=xml:/tmp/qtk/r-" in run_cmd and "--gtest_color=no" in run_cmd
    assert [(c.name, c.status) for c in result.cases] == [
        ("Passes", "passed"),
        ("Fails", "failed"),
        ("Skipped", "skipped"),
    ]
    assert "Which is: 4" in result.cases[1].detail
    assert not result.passed
    assert fake.calls[-1][1].startswith("rm -rf /tmp/qtk/r-")  # staging folder removed


def test_catch2_report_is_read(tmp_path: Path) -> None:
    binary = program(tmp_path, "catch2_mixed", b"--reporter junit")
    fake = fake_target({"catch2_mixed": 1}, {"catch2_mixed": "catch2_mixed.xml"})
    [result] = testing.run_tests(fake, [binary], testing.TestOptions(), backtracer=fake_backtrace)
    assert [(c.name, c.status) for c in result.cases] == [("passes", "passed"), ("fails", "failed")]
    assert "4 == 5" in result.cases[1].detail


def test_crash_gets_a_backtrace_and_others_still_run(tmp_path: Path) -> None:
    crashy, ok = program(tmp_path, "crashy"), program(tmp_path, "ok")
    fake = fake_target({"crashy": 139, "ok": 0})
    results = testing.run_tests(
        fake, [crashy, ok], testing.TestOptions(), backtracer=fake_backtrace
    )
    crash, fine = results
    assert crash.signal == "SIGSEGV" and crash.core == "/data/var/dumper/crashy.core"
    [case] = crash.cases
    assert case.status == "error" and case.message == "killed by SIGSEGV (exit code 139)"
    assert "parse_header" in case.detail and "crashy output" in case.detail
    assert fine.passed and [c.status for c in fine.cases] == ["passed"]


def test_hang_is_a_timeout_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter(range(0, 1000, 10))  # every reading 10 s later: the 2 s limit has passed
    monkeypatch.setattr(testing.time, "monotonic", lambda: next(clock))
    fake = fake_target({"hang": 124})
    [result] = testing.run_tests(
        fake, [program(tmp_path, "hang")], testing.TestOptions(timeout=2), backtracer=fake_backtrace
    )
    assert result.timed_out and result.signal is None
    assert result.cases[0].message == "timed out after 2s"
    assert any("timeout -k 5 2 " in c[1] for c in fake.calls)


def test_framework_without_report_and_bad_exit(tmp_path: Path) -> None:
    binary = program(tmp_path, "gtest_broken", b"gtest_output")
    [result] = testing.run_tests(
        fake_target({"gtest_broken": 3}), [binary], testing.TestOptions(), backtracer=fake_backtrace
    )
    assert result.notes == ["no gtest report (results.xml) was written"]
    assert [(c.status, c.message) for c in result.cases] == [("failed", "exit code 3")]


def test_missing_binary_or_framework_is_a_user_error(tmp_path: Path) -> None:
    with pytest.raises(QtkError, match="no such file"):
        testing.run_tests(FakeTransport(), [tmp_path / "nope"], testing.TestOptions())
    with pytest.raises(QtkError, match="unknown framework"):
        testing.run_tests(
            FakeTransport(), [program(tmp_path, "p")], testing.TestOptions(framework="pytest")
        )


def test_cli_writes_junit_and_passes_program_args(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = TargetStore(path=tmp_path / "targets.toml")
    store.add(Target("vm", "10.0.0.2"))
    crashy, ok = program(tmp_path, "crashy"), program(tmp_path, "ok")
    fake = fake_target({"crashy": 139, "ok": 0})
    out = tmp_path / "junit.xml"
    argv = ["test", str(crashy), str(ok), "--junit", str(out), "--no-backtrace", "--", "-v", "--x"]
    assert main(argv, store=store, transport_factory=lambda _t: fake) == 1
    assert any(c[1].endswith("/crashy -v --x") for c in fake.calls if "timeout" in c[1])
    text = capsys.readouterr().out
    assert "FAIL  crashy" in text and "PASS  ok" in text and "FAILED: 2 tests, 1 failed" in text
    cases = junit.parse(out.read_text(encoding="utf-8"), default_suite="x")
    assert [(c.name, c.status) for c in cases] == [("crashy", "error"), ("ok", "passed")]
    assert not any(c[1] == "pidin arg" for c in fake.calls)  # --no-backtrace


def test_cli_json_and_exit_code_zero_when_all_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = TargetStore(path=tmp_path / "targets.toml")
    store.add(Target("vm", "10.0.0.2"))
    fake = fake_target({"ok": 0})
    argv = ["test", "--json", str(program(tmp_path, "ok"))]
    assert main(argv, store=store, transport_factory=lambda _t: fake) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["passed"] and data["summary"] == {
        "tests": 1,
        "failures": 0,
        "errors": 0,
        "skipped": 0,
    }


def test_exit_124_before_the_limit_is_the_programs_own_code(tmp_path: Path) -> None:
    [result] = testing.run_tests(
        fake_target({"quick": 124}), [program(tmp_path, "quick")], testing.TestOptions()
    )
    assert not result.timed_out
    assert [(c.status, c.message) for c in result.cases] == [("failed", "exit code 124")]


def test_crash_without_dumper_dir_says_why(tmp_path: Path) -> None:
    fake = fake_target({"crashy": 139})
    responder = fake.responder
    fake.responder = lambda c: RunResult(0, "") if c == "pidin arg" else responder(c)
    [result] = testing.run_tests(fake, [program(tmp_path, "crashy")], testing.TestOptions())
    assert result.notes == ["no backtrace: dumper is not running with a -d directory"]


def cpputest_target(exit_code: int, listing: str) -> FakeTransport:
    """A target running tests/e2e/c/cpputest_mixed.cpp: one report per group, -ln listing."""

    def responder(cmd: str) -> RunResult:
        if cmd == "pidin arg":
            return RunResult(0, DUMPER)
        if cmd.endswith(" -ln"):
            return RunResult(0, listing)
        if "-ojunit" in cmd:
            return RunResult(exit_code)
        if cmd.startswith("ls "):
            return RunResult(0, "cpputest_Math.xml\ncpputest_mixed\n")
        return RunResult(0)

    def on_pull(remote: str, local: Path) -> None:
        assert remote.endswith("/cpputest_Math.xml")
        shutil.copy(FIXTURES / "cpputest_Math.xml", local)

    return FakeTransport(responder=responder, on_pull=on_pull)


def test_cpputest_report_is_read(tmp_path: Path) -> None:
    listing = "Math.NotReadyYet Math.CatchesAWrongExpectation Math.AddsSmallNumbers"
    fake = cpputest_target(1, listing)
    options = testing.TestOptions(framework="cpputest")
    [result] = testing.run_tests(fake, [program(tmp_path, "cpputest_mixed")], options)
    statuses = {c.name: c.status for c in result.cases}
    assert statuses == {
        "NotReadyYet": "skipped",
        "CatchesAWrongExpectation": "failed",
        "AddsSmallNumbers": "passed",
    }
    failure = next(c for c in result.cases if c.status == "failed")
    assert failure.message.splitlines() == [
        "tests/e2e/c/cpputest_mixed.cpp:12: LONGS_EQUAL(6, add(2, 3)) failed",
        " expected <6 (0x6)>",  # XML turns the tab inside an attribute into a space
        " but was  <5 (0x5)>",
    ]
    assert result.notes == []


def test_cpputest_tests_missing_from_junit_are_reported(tmp_path: Path) -> None:
    # A group that runs in two parts keeps only its last part in CppUTest's JUnit file.
    listing = "Math.Early Math.AddsSmallNumbers Math.NotReadyYet Math.CatchesAWrongExpectation"
    passed = cpputest_target(0, listing)
    options = testing.TestOptions(framework="cpputest", args=["-g", "Math"])
    [result] = testing.run_tests(passed, [program(tmp_path, "cpputest_mixed")], options)
    assert result.notes == [
        "1 test ran but CppUTest's JUnit files do not list them "
        "(a test group that runs in two parts keeps only its last part)"
    ]
    assert ("Math", "Early", "passed") in [(c.suite, c.name, c.status) for c in result.cases]
    listing_cmd = next(c[1] for c in passed.calls if c[1].endswith(" -ln"))
    assert "/cpputest_mixed -g Math -ln" in listing_cmd

    failed = cpputest_target(1, listing)
    [result] = testing.run_tests(failed, [program(tmp_path, "cpputest_mixed")], options)
    assert "Early" not in [c.name for c in result.cases]  # its result is unknown
    assert len(result.notes) == 1
