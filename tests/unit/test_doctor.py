"""qtk doctor against `pidin info` and `df -k /tmp` captured from the QNX 8.0 VM."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qtk import doctor
from qtk.cli import main
from qtk.errors import QtkError
from qtk.parsers import parse_df_available_kb, parse_pidin_info
from qtk.target import Target, TargetStore
from qtk.transport import RunResult
from tests.unit.fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
PIDIN_INFO = (FIXTURES / "pidin_info.txt").read_text(encoding="utf-8")
DF = (FIXTURES / "df_k_tmp.txt").read_text(encoding="utf-8")
DUMPER = "  159756 dumper -U 30:30 -d /data/var/dumper -M 1000 -D cores\n"


def test_parse_real_outputs() -> None:
    info = parse_pidin_info(PIDIN_INFO)
    assert info is not None
    assert (info.cpu, info.release, info.free_mb, info.total_mb) == ("X86_64", "8.0.0", 7917, 8191)
    assert parse_df_available_kb(DF) == 489012
    assert parse_pidin_info("Linux") is None and parse_df_available_kb("") is None


def sdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    host_bin = tmp_path / "host" / "usr" / "bin"
    host_bin.mkdir(parents=True)
    for tool in ("gcov", "gdb", "addr2line"):
        (host_bin / f"ntox86_64-{tool}").write_text("")
    lib = tmp_path / "target" / "x86_64" / "lib"
    lib.mkdir(parents=True)
    (lib / "libasan.so.8").write_text("")
    afl = tmp_path / "afl-fuzz"
    afl.write_text("")
    monkeypatch.setenv("QNX_HOST", str(tmp_path / "host"))
    monkeypatch.setenv("QNX_TARGET", str(tmp_path / "target"))
    monkeypatch.setenv("QTK_AFL_FUZZ", str(afl))
    # ssh and scp are on PATH; the SDK tools are found through $QNX_HOST.
    monkeypatch.setattr(
        doctor.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("ssh", "scp") else None
    )


def healthy(cmd: str) -> RunResult:
    if cmd == "pidin info":
        return RunResult(0, PIDIN_INFO)
    if cmd == "df -k /tmp":
        return RunResult(0, DF)
    if cmd == "pidin arg":
        return RunResult(0, DUMPER)
    if "librcheck.so" in cmd:
        return RunResult(0, "/system/lib/librcheck.so\n")
    return RunResult(1)


def test_everything_present(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sdk(tmp_path, monkeypatch)
    checks = doctor.run(FakeTransport(responder=healthy))
    assert [c.status for c in checks] == ["ok"] * len(checks)
    names = [c.name for c in checks]
    assert names[:6] == ["ssh", "qnx", "memory", "disk", "dumper", "librcheck"]
    assert {"gcov", "gdb", "addr2line", "libasan", "afl-fuzz"} <= set(names)


def test_small_target_without_dumper_or_librcheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk(tmp_path, monkeypatch)
    small = PIDIN_INFO.replace("FreeMem:7917MB/8191MB", "FreeMem:900MB/1024MB")

    def responder(cmd: str) -> RunResult:
        if cmd == "pidin info":
            return RunResult(0, small)
        if cmd == "df -k /tmp":
            return RunResult(0, DF.replace("489012", "2048"))
        return RunResult(0, "")

    checks = {c.name: c for c in doctor.run(FakeTransport(responder=responder))}
    for name in ("memory", "disk", "dumper", "librcheck"):
        assert checks[name].status == "warn" and checks[name].fix, name
    assert "qtk sanitize" in checks["memory"].needed_by
    assert checks["librcheck"].needed_by == "qtk memcheck"


def test_unreachable_target_still_checks_the_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk(tmp_path, monkeypatch)
    monkeypatch.delenv("QTK_AFL_FUZZ")

    def responder(_cmd: str) -> RunResult:
        raise QtkError("cannot reach target fake (10.0.0.2): No route to host")

    checks = doctor.run(FakeTransport(responder=responder))
    assert checks[0].name == "ssh" and checks[0].status == "fail"
    assert "No route to host" in checks[0].detail
    assert checks[-1].name == "afl-fuzz" and checks[-1].status == "warn"
    assert "gcov" in [c.name for c in checks]


def test_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sdk(tmp_path, monkeypatch)
    store = TargetStore(path=tmp_path / "targets.toml")
    assert main(["doctor"], store=store) == 1
    out = capsys.readouterr().out
    assert "FAIL  target" in out and "fix: qtk target add" in out and "FAILED: 1 failure" in out

    store.add(Target("vm", "10.0.0.2"))
    fake = FakeTransport(responder=healthy)
    assert main(["doctor"], store=store, transport_factory=lambda _t: fake) == 0
    assert "ready: 0 warnings" in capsys.readouterr().out
    assert main(["doctor", "--json"], store=store, transport_factory=lambda _t: fake) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] and data["checks"][0] == {
        "name": "target",
        "status": "ok",
        "detail": "vm (10.0.0.2)",
        "fix": "",
        "needed_by": "",
    }
