import json
import re
import zipfile
from pathlib import Path

import pytest

from qtk import bugreport, cores, device
from qtk.cli import format_log, main
from qtk.errors import QtkError
from qtk.parsers import parse_slog2_line
from qtk.target import Target, TargetStore
from qtk.transport import RunResult

from .fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
PIDIN = (FIXTURES / "pidin_qtk.txt").read_text(encoding="utf-8")
SLOG = (FIXTURES / "slog2info_qtk.txt").read_text(encoding="utf-8")
WARNING_LINE = next(line for line in SLOG.splitlines() if "SLOG2_WARNING" in line)
PIDIN_ARGS = (
    "     pid Arguments\n"
    "  159756 dumper -U 30:30 -d /data/var/dumper -M 1000 -D cores \n"
    " 1277974 grep -i dumper \n"
)
LS_REAL = (FIXTURES / "ls_dumper.txt").read_text(encoding="utf-8")  # QNX 8.0, ISO dates
LS_CORES = (
    "total 2\n"
    "-rw-r-----  1 0 30     4096 2026-12-09 12:00 crashy.core\n"
    "-rw-r--r--  1 0  0 99999999 Dec 09 11:00 huge core.core\n"
    "drwxr-xr-x  2 0  0     4096 2026-12-09 10:00 subdir\n"
)
FOLLOW = (FIXTURES / "slog2info_follow.txt").read_text(encoding="utf-8")  # slog2info -W, live


def qnx_responder(cmd: str) -> RunResult:
    if cmd.startswith("pidin -F"):
        return RunResult(0, PIDIN)
    if cmd.startswith("slog2info"):
        return RunResult(0, SLOG)
    if cmd == "pidin arg":
        return RunResult(0, PIDIN_ARGS)
    if cmd.startswith("ls -lnt"):
        return RunResult(0, LS_CORES)
    return RunResult(0, f"output of {cmd}\n")


@pytest.fixture
def store(tmp_path: Path) -> TargetStore:
    s = TargetStore(path=tmp_path / "targets.toml")
    s.add(Target("vm", "10.0.0.2"))
    return s


# -- ps ---------------------------------------------------------------------------------


def test_ps_rejects_non_qnx_output() -> None:
    with pytest.raises(QtkError, match="no threads"):
        device.ps(FakeTransport(responder=lambda _c: RunResult(0, "hello\n")))


def test_ps_json_groups_threads(store: TargetStore, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeTransport(responder=qnx_responder)
    assert main(["ps", "--json"], store=store, transport_factory=lambda _t: fake) == 0
    procs = json.loads(capsys.readouterr().out)
    assert procs[0]["pid"] == 1
    assert procs[0]["threads"] > 1
    assert fake.calls[0][1].startswith("pidin -F '%a|%b|")


def test_ps_blocked_names_the_server(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=qnx_responder)
    assert main(["ps", "--blocked"], store=store, transport_factory=lambda _t: fake) == 0
    out = capsys.readouterr().out
    assert "ksh (57351/1) REPLY: waiting for a reply from" in out


def test_ps_name_filter(store: TargetStore, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeTransport(responder=qnx_responder)
    main(["ps", "--threads", "--json", "io-sock"], store=store, transport_factory=lambda _t: fake)
    threads = json.loads(capsys.readouterr().out)
    assert threads
    assert {t["name"] for t in threads} == {"io-sock"}


# -- logs -------------------------------------------------------------------------------


def test_logs_level_filter(store: TargetStore, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeTransport(responder=qnx_responder)
    args = ["logs", "--level", "warning", "--json"]
    assert main(args, store=store, transport_factory=lambda _t: fake) == 0
    entries = json.loads(capsys.readouterr().out)
    assert entries
    assert all(e["level"] <= 3 for e in entries)
    assert fake.calls[0][1] == "slog2info -f -S -t"


def test_logs_grep_pid_and_tail(store: TargetStore, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeTransport(responder=qnx_responder)
    args = ["logs", "--grep", "PCI SERVER", "--pid", "28676", "--tail", "1", "--json"]
    main(args, store=store, transport_factory=lambda _t: fake)
    entries = json.loads(capsys.readouterr().out)
    assert len(entries) == 1
    assert entries[0]["pid"] == 28676


def test_logs_tail_larger_than_the_log_keeps_everything(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=qnx_responder)
    main(["logs", "--json"], store=store, transport_factory=lambda _t: fake)
    everything = json.loads(capsys.readouterr().out)
    args = ["logs", "--tail", str(len(everything) + 5), "--json"]
    main(args, store=store, transport_factory=lambda _t: fake)
    assert json.loads(capsys.readouterr().out) == everything


def test_logs_tail_zero_and_follow_conflict(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=qnx_responder)
    assert main(["logs", "-n", "0", "--json"], store=store, transport_factory=lambda _t: fake) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main(["logs", "-f", "-n", "1"], store=store, transport_factory=lambda _t: fake) == 1
    assert "--follow" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["logs", "-n", "-3"], store=store, transport_factory=lambda _t: fake)


def test_ps_blocked_with_name_filter_still_names_the_server(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=qnx_responder)
    main(["ps", "--blocked", "ksh"], store=store, transport_factory=lambda _t: fake)
    out = capsys.readouterr().out
    assert "ksh (57351/1) REPLY: waiting for a reply from devc-ser8250 (49157)" in out


def test_logs_bad_regex_is_a_user_error(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=qnx_responder)
    assert main(["logs", "--grep", "("], store=store, transport_factory=lambda _t: fake) == 1
    assert capsys.readouterr().err.startswith("qtk: error:")


def test_follow_uses_live_mode_and_buffers() -> None:
    fake = FakeTransport(responder=lambda _c: RunResult(0, WARNING_LINE + "\n"))
    entries = list(
        device.follow_logs(fake, device.LogFilter(), buffers=["devb_eide"], history=False)
    )
    assert fake.calls[0] == ("lines", "slog2info -f -S -t -W -b devb_eide")
    assert entries[0].severity == "WARNING"


def test_follow_keeps_continuation_lines() -> None:
    text = "1796812752.240  app.42  main  1  0  SLOG2_ERROR  first\n  second\n"
    fake = FakeTransport(responder=lambda _c: RunResult(0, text))
    entries = list(device.follow_logs(fake, device.LogFilter(pattern=re.compile("app"))))
    assert [e.message for e in entries] == ["first", "  second"]


def test_follow_real_live_stream() -> None:
    """Live output (slog2info -W) captured while tests/e2e/c/slog_hello.c wrote two entries."""
    fake = FakeTransport(responder=lambda _c: RunResult(0, FOLLOW))
    entries = list(device.follow_logs(fake, device.LogFilter()))
    markers = sum("-----ONLINE-----" in line for line in FOLLOW.splitlines())
    assert markers > 0
    assert len(entries) == len(FOLLOW.splitlines()) - markers
    assert all(e.severity != "SHUTDOWN" for e in entries)
    ours = [e for e in entries if e.buffer_set == "qtk_test"]
    assert [(e.message, e.severity, e.buffer) for e in ours] == [
        ("first live line", "WARNING", "main"),
        ("second live line", "WARNING", "main"),
    ]


def test_extra_buffer_sets_keep_the_process_name_and_pid() -> None:
    line = next(x for x in FOLLOW.splitlines() if "..0 " in x and "slog*" in x)
    entry = parse_slog2_line(line)
    assert entry is not None
    assert (entry.buffer_set, entry.pid, entry.buffer) == ("sshd_session", 2850839, "slog")


def test_format_log_plain_and_colored() -> None:
    entry = parse_slog2_line(WARNING_LINE)
    assert entry is not None
    plain = format_log(entry, color=False)
    assert "WARN devb_eide[65544] slog: PCI WARN" in plain
    assert "\033[" not in plain
    assert format_log(entry, color=True).startswith("\033[33m")


# -- bugreport --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (PIDIN_ARGS, "/data/var/dumper"),
        ("  12 /proc/boot/dumper -d/tmp/cores\n", "/tmp/cores"),
        ("  12 dumper\n", None),  # no -d: we don't guess dumper's default directory
        ("  5 grep -i dumper\n  12 dumper -d /data/var/dumper\n", "/data/var/dumper"),
        ("  5 vi dumper -d /nope\n", None),
        ("  12 ksh\n", None),
    ],
)
def test_find_dump_dir(args: str, expected: str | None) -> None:
    assert cores.find_dump_dir(args) == expected


def test_list_cores_skips_directories() -> None:
    fake = FakeTransport(responder=qnx_responder)
    assert cores.list_cores(fake, "/data/var/dumper") == [
        ("crashy.core", 4096),
        ("huge core.core", 99999999),
    ]
    assert fake.calls[0][1] == "ls -lnt /data/var/dumper"


def test_parse_ls_real_qnx_output() -> None:
    assert cores.parse_ls(LS_REAL) == [("crashy.core", 1658880)]


def test_bugreport_zip_contents(tmp_path: Path) -> None:
    def write_core(_remote: str, local: Path) -> None:
        local.write_bytes(b"\x7fELF core")

    fake = FakeTransport(responder=qnx_responder, on_pull=write_core)
    out = tmp_path / "report.zip"
    report = bugreport.collect(fake, out, max_core_bytes=1024 * 1024)

    assert report.dump_dir == "/data/var/dumper"
    assert report.cores == ["crashy.core"]
    assert report.skipped_cores == ["huge core.core (99999999 bytes, over limit)"]
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
        assert {"manifest.json", "processes/processes.json", "logs/slog2info.json"} <= names
        assert "cores/crashy.core" in names
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["target"]["name"] == "fake"
        assert len(manifest["commands"]) == len(bugreport.COMMANDS)
        assert json.loads(zf.read("processes/processes.json"))[0]["pid"] == 1


def test_bugreport_without_cores(tmp_path: Path) -> None:
    fake = FakeTransport(responder=qnx_responder)
    report = bugreport.collect(fake, tmp_path / "r.zip", include_cores=False)
    assert report.cores == []
    assert not any(c[0] == "pull" for c in fake.calls)


def test_bugreport_survives_a_timeout_and_a_failed_core_copy(tmp_path: Path) -> None:
    class Flaky(FakeTransport):
        def run(
            self, command: str, *, stream: bool = False, timeout: float | None = None
        ) -> RunResult:
            if command == "pidin mem":
                raise QtkError("command timed out after 60s on fake")
            return super().run(command, stream=stream, timeout=timeout)

        def pull(self, remote: str, local: Path) -> None:
            raise QtkError("copy failed: scp: permission denied")

    out = tmp_path / "r.zip"
    report = bugreport.collect(Flaky(responder=qnx_responder), out)
    assert out.exists()
    timed_out = [c for c in report.commands if c["exit_code"] is None]
    assert [c["file"] for c in timed_out] == ["processes/pidin_mem.txt"]
    assert report.cores == []
    assert report.skipped_cores[0].startswith("crashy.core (copy failed:")


def test_bugreport_unreachable_target_is_an_error(tmp_path: Path) -> None:
    class Down(FakeTransport):
        def run(
            self, command: str, *, stream: bool = False, timeout: float | None = None
        ) -> RunResult:
            raise QtkError("cannot reach target fake")

    with pytest.raises(QtkError, match="cannot reach"):
        bugreport.collect(Down(), tmp_path / "r.zip")
    assert not (tmp_path / "r.zip").exists()


def test_bugreport_records_failed_commands(tmp_path: Path) -> None:
    def responder(cmd: str) -> RunResult:
        return RunResult(1, "", "not found") if cmd == "ifconfig" else qnx_responder(cmd)

    report = bugreport.collect(FakeTransport(responder=responder), tmp_path / "r.zip")
    failed = [c for c in report.commands if c["exit_code"] != 0]
    assert failed == [
        {
            "file": "system/ifconfig.txt",
            "command": "ifconfig",
            "exit_code": 1,
            "stderr": "not found",
        }
    ]


def test_bugreport_never_copies_core_names_that_could_escape(tmp_path: Path) -> None:
    hostile = (
        "-rw-r--r--  1 0  0 10 2026-12-09 10:00 ..\\..\\evil.core\n"
        "-rw-r--r--  1 0  0 10 2026-12-09 10:00 C:evil.core\n"
        "-rw-r--r--  1 0  0 10 2026-12-09 10:00 -oProxyCommand=x\n"
        "-rw-r--r--  1 0  0 10 2026-12-09 10:00 ok.core\n"
    )

    def responder(cmd: str) -> RunResult:
        return RunResult(0, hostile) if cmd.startswith("ls -lnt") else qnx_responder(cmd)

    fake = FakeTransport(responder=responder, on_pull=lambda _r, local: local.write_bytes(b"x"))
    report = bugreport.collect(fake, tmp_path / "r.zip")
    assert report.cores == ["ok.core"]
    assert len(report.skipped_cores) == 3
    assert all("unusual file name" in s for s in report.skipped_cores)
    assert [c[1] for c in fake.calls if c[0] == "pull"] == ["/data/var/dumper/ok.core"]


def test_bugreport_adds_backtraces_for_known_binaries(tmp_path: Path) -> None:
    binary = tmp_path / "crashy"
    binary.write_bytes(b"\x7fELF")

    def backtracer(core: Path, local: Path) -> str:
        assert core.name == "crashy.core" and local == binary
        return "#0  parse_header (packet=0x0) at crashy.c:8"

    fake = FakeTransport(responder=qnx_responder, on_pull=lambda _r, p: p.write_bytes(b"core"))
    out = tmp_path / "r.zip"
    report = bugreport.collect(
        fake, out, max_core_bytes=2**24, binaries={"crashy": binary}, backtracer=backtracer
    )
    assert report.backtraces == ["crashy.core"]
    with zipfile.ZipFile(out) as zf:
        assert "parse_header" in zf.read("cores/crashy.core.backtrace.txt").decode()


def test_bugreport_backtrace_failure_is_noted_not_fatal(tmp_path: Path) -> None:
    def broken(_core: Path, _binary: Path) -> str:
        raise QtkError("gdb could not read crashy.core: bad")

    fake = FakeTransport(responder=qnx_responder, on_pull=lambda _r, p: p.write_bytes(b"core"))
    report = bugreport.collect(
        fake, tmp_path / "r.zip", binaries={"crashy": tmp_path}, backtracer=broken
    )
    assert report.cores == ["crashy.core"]
    assert report.backtraces == []
    assert report.backtrace_errors == ["crashy.core: gdb could not read crashy.core: bad"]


def test_backtrace_command_needs_both_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["backtrace", str(tmp_path / "x.core"), str(tmp_path / "x")]) == 1
    assert "no such file" in capsys.readouterr().err
