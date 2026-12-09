import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from qtk import coverage
from qtk.cli import main
from qtk.device import RunOptions
from qtk.errors import QtkError
from qtk.target import Target, TargetStore

from .fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
# Real gcovr summary of examples/ringbuf after running its test on QNX 8.0.
SUMMARY = (FIXTURES / "gcovr_summary.json").read_text(encoding="utf-8")
BUILD = "/mnt/d/proj/build"  # where the binary was built, as embedded in it


def fake_binary(path: Path, *gcda: str) -> Path:
    body = b"\x7fELF\x00junk\x00"
    for name in gcda:
        body += name.encode() + b"\x00more\x00"
    path.write_bytes(body)
    return path


@pytest.fixture
def build_dir(tmp_path: Path) -> Path:
    d = tmp_path / "build"
    (d / "sub").mkdir(parents=True)
    (d / "ringbuf.gcno").write_bytes(b"gcno")
    (d / "sub" / "test.gcno").write_bytes(b"gcno")
    return d


def test_embedded_paths(tmp_path: Path) -> None:
    binary = fake_binary(
        tmp_path / "t", f"{BUILD}/ringbuf.gcda", f"{BUILD}/sub/test.gcda", "C:\\w\\b\\x.gcda"
    )
    assert coverage.embedded_gcda_paths(binary) == [
        f"{BUILD}/ringbuf.gcda",
        f"{BUILD}/sub/test.gcda",
        "C:/w/b/x.gcda",
    ]


def test_map_gcda_strip_and_files(build_dir: Path) -> None:
    mapping = coverage.map_gcda(
        [f"{BUILD}/ringbuf.gcda", f"{BUILD}/sub/test.gcda", "/elsewhere/lib.gcda"], build_dir
    )
    assert mapping.strip == 4  # mnt/d/proj/build is dropped; the rest is relative to it
    assert mapping.files == ("ringbuf.gcda", "sub/test.gcda")
    assert mapping.unmatched == ("/elsewhere/lib.gcda",)


def test_map_gcda_errors(tmp_path: Path, build_dir: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(QtkError, match=r"no \.gcno"):
        coverage.map_gcda([f"{BUILD}/ringbuf.gcda"], empty)
    with pytest.raises(QtkError, match="none of the binary's coverage files"):
        coverage.map_gcda(["/other/thing.gcda"], build_dir)
    with pytest.raises(QtkError, match="different roots"):
        coverage.map_gcda(["/a/ringbuf.gcda", "/b/c/sub/test.gcda"], build_dir)


def test_run_requires_instrumentation(tmp_path: Path, build_dir: Path) -> None:
    binary = fake_binary(tmp_path / "plain")
    with pytest.raises(QtkError, match="no coverage instrumentation"):
        coverage.run(FakeTransport(), binary, build_dir, RunOptions())


def target_writes(*rels: str):  # type: ignore[no-untyped-def]
    """on_pull hook: pretend the target produced these .gcda files."""

    def write(_remote: str, local: Path) -> None:
        for rel in rels:
            path = local / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"counts:" + rel.encode())

    return write


def test_run_sets_prefix_and_brings_files_home(tmp_path: Path, build_dir: Path) -> None:
    binary = fake_binary(tmp_path / "t", f"{BUILD}/ringbuf.gcda", f"{BUILD}/sub/test.gcda")
    fake = FakeTransport(on_pull=target_writes("ringbuf.gcda"))
    result = coverage.run(fake, binary, build_dir, RunOptions(args=["--quick"]))

    commands = [c[1] for c in fake.calls if c[0] == "run"]
    remote = next(c for c in commands if "GCOV_PREFIX=" in c)
    assert "GCOV_PREFIX=/tmp/qtk/cov-" in remote
    assert "GCOV_PREFIX_STRIP=4" in remote
    assert remote.endswith("rc=$?; rm -f /tmp/qtk/t; exit $rc")
    assert not any(c[0] == "push" and c[1].endswith("seed") for c in fake.calls)  # nothing yet
    assert any(c.startswith("mkdir -p /tmp/qtk/cov-") for c in commands)
    assert commands[-1].startswith("rm -rf /tmp/qtk/cov-")  # cleaned up on the target
    assert (build_dir / "ringbuf.gcda").read_bytes() == b"counts:ringbuf.gcda"
    assert result.updated == ["ringbuf.gcda"]
    assert result.missing == ["sub/test.gcda"]


def test_run_seeds_existing_counts_so_the_target_adds_to_them(
    tmp_path: Path, build_dir: Path
) -> None:
    (build_dir / "ringbuf.gcda").write_bytes(b"old")
    binary = fake_binary(tmp_path / "t", f"{BUILD}/ringbuf.gcda")
    seeded: list[bytes] = []

    class Recording(FakeTransport):
        def push(self, local: Path, remote: str) -> None:
            if local.is_dir():
                seeded.append((local / "ringbuf.gcda").read_bytes())
            super().push(local, remote)

    fake = Recording(on_pull=target_writes("ringbuf.gcda"))
    coverage.run(fake, binary, build_dir, RunOptions())
    assert seeded == [b"old"]
    seed_push = next(c for c in fake.calls if c[0] == "push" and c[1].endswith("seed"))
    assert seed_push[2].startswith("/tmp/qtk/cov-")


def test_embedded_path_must_be_a_whole_string(tmp_path: Path) -> None:
    binary = tmp_path / "t"
    binary.write_bytes(b"\x00x/y:/mnt/d/p/build/a.gcda\x00\x00/mnt/d/p/build/b.gcda\x00")
    assert coverage.embedded_gcda_paths(binary) == ["/mnt/d/p/build/b.gcda"]


def test_run_rejects_windows_built_binary(tmp_path: Path, build_dir: Path) -> None:
    binary = fake_binary(tmp_path / "t", "C:\\proj\\build\\ringbuf.gcda")
    with pytest.raises(QtkError, match="non-POSIX paths"):
        coverage.run(FakeTransport(), binary, build_dir, RunOptions())


def test_reset_first_happens_only_after_validation(tmp_path: Path, build_dir: Path) -> None:
    (build_dir / "ringbuf.gcda").write_bytes(b"keep me")
    with pytest.raises(QtkError, match="no such file"):
        coverage.run(FakeTransport(), tmp_path / "typo", build_dir, RunOptions(), reset_first=True)
    assert (build_dir / "ringbuf.gcda").read_bytes() == b"keep me"
    binary = fake_binary(tmp_path / "t", f"{BUILD}/ringbuf.gcda")
    fake = FakeTransport(on_pull=target_writes("ringbuf.gcda"))
    coverage.run(fake, binary, build_dir, RunOptions(), reset_first=True)
    assert not any(c[0] == "push" and c[1].endswith("seed") for c in fake.calls)


def test_stale_gcda_from_an_older_build_is_dropped(tmp_path: Path, build_dir: Path) -> None:
    gcda = build_dir / "ringbuf.gcda"
    gcda.write_bytes(b"old build")
    gcno = build_dir / "ringbuf.gcno"
    os.utime(gcda, (1_000, 1_000))  # older than the .gcno: the object was rebuilt since
    os.utime(gcno, (2_000, 2_000))
    binary = fake_binary(tmp_path / "t", f"{BUILD}/ringbuf.gcda")
    fake = FakeTransport(on_pull=target_writes("ringbuf.gcda"))
    result = coverage.run(fake, binary, build_dir, RunOptions())
    assert result.stale == ["ringbuf.gcda"]
    assert not any(c[0] == "push" and c[1].endswith("seed") for c in fake.calls)
    assert gcda.read_bytes() == b"counts:ringbuf.gcda"


def test_reset_and_cli_reset(build_dir: Path, tmp_path: Path) -> None:
    (build_dir / "ringbuf.gcda").write_bytes(b"x")
    (build_dir / "sub" / "test.gcda").write_bytes(b"x")
    store = TargetStore(path=tmp_path / "t.toml")
    assert main(["cov", "reset", "--build-dir", str(build_dir)], store=store) == 0
    assert not list(build_dir.rglob("*.gcda"))
    assert (build_dir / "ringbuf.gcno").exists()


# -- report ---------------------------------------------------------------------------


def gcovr_stub(calls: list[list[str]]) -> coverage.Runner:
    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        Path(args[args.index("--json-summary") + 1]).write_text(SUMMARY, encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, stdout="TOTAL 60 58 96%\n", stderr="")

    return run


def report_options(build_dir: Path, tmp_path: Path, **kw: object) -> coverage.ReportOptions:
    (build_dir / "ringbuf.gcda").write_bytes(b"x")
    return coverage.ReportOptions(
        build_dir=build_dir,
        root=tmp_path,
        gcov=sys.executable,
        **kw,  # type: ignore[arg-type]
    )


def test_report_reads_real_gcovr_summary(build_dir: Path, tmp_path: Path) -> None:
    calls: list[list[str]] = []
    options = report_options(
        build_dir,
        tmp_path,
        html=tmp_path / "html",
        cobertura=tmp_path / "c.xml",
        exclude=["test_.*"],
    )
    summary = coverage.report(options, runner=gcovr_stub(calls))
    assert (summary.line_percent, summary.lines_covered, summary.lines_total) == (96.7, 58, 60)
    assert summary.function_percent == 100.0
    args = calls[0]
    assert args[1:3] == ["-m", "gcovr"]
    assert args[args.index("--gcov-executable") + 1] == sys.executable
    assert args[args.index("--exclude") + 1] == "test_.*"
    assert args[args.index("--html-details") + 1] == str(tmp_path / "html" / "index.html")
    assert args[-1] == str(build_dir)
    assert (tmp_path / "html").is_dir()


def test_report_errors(build_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(QtkError, match="run `qtk cov run` first"):
        coverage.report(coverage.ReportOptions(build_dir=build_dir, root=tmp_path))
    options = report_options(build_dir, tmp_path)

    def broken(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="boom\ngcov: bad version")

    with pytest.raises(QtkError, match="gcovr failed: gcov: bad version"):
        coverage.report(options, runner=broken)
    with pytest.raises(QtkError, match="gcov not found"):
        coverage.find_gcov("no-such-gcov-anywhere")


def test_find_gcov_uses_qnx_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gcov = tmp_path / "usr" / "bin" / coverage.DEFAULT_GCOV
    gcov.parent.mkdir(parents=True)
    gcov.write_text("")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("QNX_HOST", str(tmp_path))
    assert coverage.find_gcov(None) == str(gcov)
    monkeypatch.delenv("QNX_HOST")
    with pytest.raises(QtkError, match=r"qnxsdp-env\.sh"):
        coverage.find_gcov(None)


@pytest.mark.parametrize(("fail_under", "code"), [(90, 0), (96.7, 0), (97, 1)])
def test_cli_fail_under_gate(
    fail_under: float,
    code: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = coverage.Summary(96.7, 58, 60, 83.3, 100.0, "TOTAL 60 58 96%")
    monkeypatch.setattr(coverage, "report", lambda _options: summary)
    store = TargetStore(path=tmp_path / "t.toml")
    args = ["cov", "report", "--fail-under", str(fail_under), "--json"]
    assert main(args, store=store) == code
    out = capsys.readouterr()
    data = json.loads(out.out)
    assert data["passed"] is (code == 0)
    assert data["line_percent"] == 96.7
    if code:
        assert "below --fail-under 97%" in out.err


def test_cli_fail_under_must_be_a_percentage(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["cov", "report", "--fail-under", "120"], store=TargetStore(path=tmp_path / "t"))


def test_cli_cov_run_returns_program_exit_code(
    tmp_path: Path, build_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    binary = fake_binary(build_dir / "test_ringbuf", f"{BUILD}/ringbuf.gcda")
    store = TargetStore(path=tmp_path / "t.toml")
    store.add(Target("vm", "10.0.0.2"))

    def responder(cmd: str):  # type: ignore[no-untyped-def]
        from qtk.transport import RunResult

        return RunResult(3 if "GCOV_PREFIX" in cmd else 0)

    fake = FakeTransport(responder=responder, on_pull=target_writes("ringbuf.gcda"))
    code = main(["cov", "run", str(binary)], store=store, transport_factory=lambda _t: fake)
    assert code == 3  # a failing test still reports, and fails the CI step
    assert "1 .gcda file(s) updated" in capsys.readouterr().err


def _elf_object(path: Path, machine: int) -> None:
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[18:20] = machine.to_bytes(2, "little")
    path.write_bytes(bytes(header))


@pytest.mark.parametrize(("machine", "gcov"), [(62, "ntox86_64-gcov"), (183, "ntoaarch64-gcov")])
def test_find_gcov_matches_the_objects_cpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, machine: int, gcov: str
) -> None:
    build = tmp_path / "build"
    (build / "sub").mkdir(parents=True)
    (build / "sub" / "a.o").write_text("not an ELF file")
    _elf_object(build / "sub" / "b.o", machine)
    tool = tmp_path / "usr" / "bin" / gcov
    tool.parent.mkdir(parents=True)
    tool.write_text("")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("QNX_HOST", str(tmp_path))
    assert coverage.find_gcov(None, build) == str(tool)
