"""qtk memcheck against the real librcheck report captured from examples/buggy/leaky on QNX 8.0."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from qtk import memcheck
from qtk.cli import main
from qtk.errors import QtkError
from qtk.parsers import parse_rcheck
from qtk.target import Target, TargetStore
from qtk.transport import RunResult
from tests.unit.fakes import FakeTransport

FIXTURE = Path(__file__).parent.parent / "fixtures" / "rcheck_leaky_traced.txt"
BASE = 0x3832D8C000  # where the fixture's leaky was loaded


def leaky(tmp_path: Path) -> Path:
    path = tmp_path / "leaky"
    path.write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + b">\x00")
    return path


def fake_addr2line(args: list[str]) -> subprocess.CompletedProcess[str]:
    names = {"0x826": "make_label\nleaky.c:9", "0x874": "main\nleaky.c:19", "0x7b6": "_start\n??:0"}
    out = "\n".join(names.get(a, "??\n??:0") for a in args[5:])
    return subprocess.CompletedProcess(args, 0, out + "\n", "")


def target_with_report(report: Path | None) -> FakeTransport:
    def on_pull(remote: str, local: Path) -> None:
        if report is None:
            raise QtkError("scp: no such file")
        shutil.copy(report, local)

    return FakeTransport(responder=lambda _c: RunResult(0, "sensor-0\n"), on_pull=on_pull)


def test_parse_rcheck_real_output() -> None:
    with FIXTURE.open(encoding="utf-8") as lines:
        report = parse_rcheck(lines)
    assert [o.file.rsplit("/", 1)[-1] for o in report.objects][:2] == ["leaky", "librcheck.so.1"]
    assert report.objects[0].base == BASE
    [leak] = report.leaks
    assert (leak.function, leak.size) == ("malloc", 32)
    assert leak.stack == (BASE + 0x826, BASE + 0x874, BASE + 0x7B6)


def test_memcheck_runs_under_librcheck_and_symbolises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QNX_TARGET", raising=False)
    fake = target_with_report(FIXTURE)
    result = memcheck.run(
        fake,
        leaky(tmp_path),
        memcheck.MemcheckOptions(depth=12),
        runner=fake_addr2line,
        addr2line="python",
    )
    run_cmd = next(c[1] for c in fake.calls if "librcheck" in c[1])
    assert "LD_PRELOAD=librcheck.so" in run_cmd and "MALLOC_START_TRACING=1" in run_cmd
    assert "MALLOC_TRACEBTDEPTH=12" in run_cmd and "MALLOC_FILE=/tmp/qtk/r-" in run_cmd
    [site] = result.sites
    assert (site.count, site.bytes) == (1, 32)
    assert [str(f) for f in site.stack] == [
        "make_label (leaky.c:9)",
        "main (leaky.c:19)",
        "_start (leaky+0x7b6)",
    ]
    case = result.junit_case(fail_on_leak=True)
    assert (case.status, case.message) == ("failed", "1 leak, 32 bytes")
    assert result.junit_case(fail_on_leak=False).status == "passed"


def test_memcheck_without_report_or_addr2line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QNX_TARGET", raising=False)
    result = memcheck.run(target_with_report(None), leaky(tmp_path), memcheck.MemcheckOptions())
    assert result.sites == [] and "no report" in result.notes[0]
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("QNX_HOST", raising=False)
    result = memcheck.run(target_with_report(FIXTURE), leaky(tmp_path), memcheck.MemcheckOptions())
    assert str(result.sites[0].stack[0]) == "leaky+0x826"
    assert "stacks not symbolised" in result.notes[0]


def test_cli_fail_on_leak_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("QNX_HOST", raising=False)
    monkeypatch.delenv("QNX_TARGET", raising=False)
    store = TargetStore(path=tmp_path / "targets.toml")
    store.add(Target("vm", "10.0.0.2"))
    fake = target_with_report(FIXTURE)
    out = tmp_path / "mem.xml"
    argv = ["memcheck", "--json", "--fail-on-leak", "--junit", str(out), str(leaky(tmp_path))]
    assert main([*argv, "--", "-n", "3"], store=store, transport_factory=lambda _t: fake) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["leaks"] == 1 and data["leaked_bytes"] == 32 and not data["passed"]
    assert any(c[1].endswith("/leaky -n 3") for c in fake.calls)
    assert 'failures="1"' in out.read_text(encoding="utf-8")
    assert main(argv[:2] + argv[-1:], store=store, transport_factory=lambda _t: fake) == 0
