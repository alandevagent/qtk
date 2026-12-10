"""qtk sanitize against real ASan/UBSan reports captured from examples/buggy on QNX 8.0."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from qtk import sanitize
from qtk.cli import main
from qtk.errors import QtkError
from qtk.parsers import parse_sanitizers
from qtk.target import Target, TargetStore
from qtk.transport import RunResult
from tests.unit.fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + b">\x00"


def sdk_libs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lib = tmp_path / "target" / "x86_64" / "lib"
    lib.mkdir(parents=True)
    (lib / "libasan.so.8").write_bytes(b"a" * 100)
    (lib / "libubsan.so.1").write_bytes(b"u" * 50)
    monkeypatch.setenv("QNX_TARGET", str(tmp_path / "target"))


def san_binary(tmp_path: Path, name: str = "overflow-san") -> Path:
    path = tmp_path / name
    path.write_bytes(ELF + b"libasan.so.8\x00libubsan.so.1\x00")
    return path


def fake_addr2line(args: list[str]) -> subprocess.CompletedProcess[str]:
    names = {"0x1538": "read_after_free\noverflow.c:19", "0x1724": "main\noverflow.c:37"}
    out = "\n".join(names.get(a, "??\n??:0") for a in args[5:])
    return subprocess.CompletedProcess(args, 0, out + "\n", "")


def target(stderr: str, code: int, *, libs_present: bool = False) -> FakeTransport:
    def responder(cmd: str) -> RunResult:
        if "LD_LIBRARY_PATH" in cmd:
            return RunResult(code, "done\n", stderr)
        if cmd.startswith("ls -ln /tmp/qtk/lib/") and libs_present:
            size = 100 if "asan" in cmd else 50
            return RunResult(0, f"-rwxr-xr-x  1 0 0 {size} 2026-12-09 13:06 x\n")
        return RunResult(1 if cmd.startswith("ls") else 0)

    return FakeTransport(responder=responder)


@pytest.mark.parametrize(
    ("fixture", "tool", "kind", "top"),
    [
        ("asan_uaf.txt", "AddressSanitizer", "heap-use-after-free", 0x1538),
        ("asan_overflow.txt", "AddressSanitizer", "heap-buffer-overflow", 0x15FB),
        ("ubsan_signed.txt", "UndefinedBehaviorSanitizer", "signed integer overflow", 0x1643),
    ],
)
def test_parse_real_reports(fixture: str, tool: str, kind: str, top: int) -> None:
    [finding] = parse_sanitizers((FIXTURES / fixture).read_text(encoding="utf-8"))
    assert finding.tool == tool and finding.kind.startswith(kind)
    assert finding.stack[0].offset == top and len(finding.stack) == 3
    assert finding.stack[0].module.endswith("/overflow-san")
    assert not any("Shadow bytes" in line for line in finding.report)  # ends at SUMMARY


def test_ubsan_location() -> None:
    [finding] = parse_sanitizers((FIXTURES / "ubsan_signed.txt").read_text(encoding="utf-8"))
    assert finding.location == "overflow.c:30:18"


def test_sanitize_installs_runtimes_disables_aslr_and_symbolises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk_libs(tmp_path, monkeypatch)
    fake = target((FIXTURES / "asan_uaf.txt").read_text(encoding="utf-8"), 86)
    result = sanitize.run(
        fake,
        san_binary(tmp_path),
        sanitize.SanitizeOptions(args=["uaf"]),
        runner=fake_addr2line,
        addr2line="python",
    )
    pushes = [c[2] for c in fake.calls if c[0] == "push"]
    assert "/tmp/qtk/lib/libasan.so.8" in pushes and "/tmp/qtk/lib/libubsan.so.1" in pushes
    run_cmd = next(c[1] for c in fake.calls if "LD_LIBRARY_PATH" in c[1])
    assert "ASAN_OPTIONS=exitcode=86" in run_cmd and " on -ad env LD_LIBRARY_PATH=" in run_cmd
    assert run_cmd.endswith("/overflow-san uaf")
    [finding] = result.findings
    assert finding.stack[:2] == ["read_after_free (overflow.c:19)", "main (overflow.c:37)"]
    assert finding.stack[2] == "overflow-san+0x1435"
    case = result.junit_case()
    assert case.status == "failed"
    assert case.message == (
        "AddressSanitizer: heap-use-after-free at read_after_free (overflow.c:19)"
    )


def test_runtimes_already_on_target_are_not_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk_libs(tmp_path, monkeypatch)
    fake = target("", 0, libs_present=True)
    result = sanitize.run(fake, san_binary(tmp_path), sanitize.SanitizeOptions())
    assert result.passed and not [c for c in fake.calls if c[0] == "push" and "lib/" in c[2]]


def test_ubsan_only_build_keeps_aslr_and_exit_zero_still_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk_libs(tmp_path, monkeypatch)
    binary = tmp_path / "ub"
    binary.write_bytes(ELF + b"libubsan.so.1\x00")
    fake = target((FIXTURES / "ubsan_signed.txt").read_text(encoding="utf-8"), 0)
    result = sanitize.run(fake, binary, sanitize.SanitizeOptions(), runner=fake_addr2line)
    run_cmd = next(c[1] for c in fake.calls if "LD_LIBRARY_PATH" in c[1])
    assert " on -ad " not in run_cmd
    assert not result.passed and result.findings[0].location == "overflow.c:30:18"


def test_refusals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plain = tmp_path / "plain"
    plain.write_bytes(ELF)
    with pytest.raises(QtkError, match="not linked with a sanitizer runtime"):
        sanitize.run(FakeTransport(), plain, sanitize.SanitizeOptions())
    sdk_libs(tmp_path, monkeypatch)
    fake = target("==1==ERROR: This sanitizer needs at least 3G of RAM\n", 1)
    with pytest.raises(QtkError, match="3 GB of RAM"):
        sanitize.run(fake, san_binary(tmp_path), sanitize.SanitizeOptions())


def test_cli_json_and_junit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sdk_libs(tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("QNX_HOST", raising=False)
    store = TargetStore(path=tmp_path / "targets.toml")
    store.add(Target("vm", "10.0.0.2"))
    fake = target((FIXTURES / "asan_overflow.txt").read_text(encoding="utf-8"), 86)
    out = tmp_path / "san.xml"
    argv = ["sanitize", "--json", "--junit", str(out), str(san_binary(tmp_path)), "--", "overflow"]
    assert main(argv, store=store, transport_factory=lambda _t: fake) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["findings"][0]["kind"] == "heap-buffer-overflow"
    assert "stacks not symbolised" in data["notes"][0]
    assert 'failures="1"' in out.read_text(encoding="utf-8")


def test_user_library_path_keeps_the_runtimes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk_libs(tmp_path, monkeypatch)
    fake = target("", 0, libs_present=True)
    options = sanitize.SanitizeOptions(env={"LD_LIBRARY_PATH": "/opt/app/lib"})
    sanitize.run(fake, san_binary(tmp_path), options)
    run_cmd = next(c[1] for c in fake.calls if "LD_LIBRARY_PATH" in c[1])
    assert "LD_LIBRARY_PATH=/tmp/qtk/lib:/opt/app/lib" in run_cmd
