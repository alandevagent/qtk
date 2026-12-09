"""Parser tests against real output captured from QNX 8.0 (tests/fixtures)."""

from pathlib import Path

import pytest

from qtk.parsers import (
    group_processes,
    parse_pidin,
    parse_slog2,
    parse_slog2_line,
    severity_level,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_pidin_parses_every_thread_row() -> None:
    text = fixture("pidin_qtk.txt")
    rows = [line for line in text.splitlines()[1:] if line.strip()]
    threads = parse_pidin(text)
    assert len(threads) == len(rows)


def test_pidin_kernel_and_paths() -> None:
    threads = parse_pidin(fixture("pidin_qtk.txt"))
    kernel = threads[0]
    assert (kernel.pid, kernel.tid, kernel.name) == (1, 1, "procnto-smp-instr")
    assert kernel.path == "/proc/boot/procnto-smp-instr"
    assert kernel.thread_name == "idle_cpu_0"
    assert all(t.path.startswith("/") for t in threads)


def test_pidin_priority_and_policy() -> None:
    threads = parse_pidin(fixture("pidin_qtk.txt"))
    io_sock = next(t for t in threads if t.name == "io-sock")
    assert (io_sock.priority, io_sock.policy) == (21, "RR")
    assert any(t.policy == "INTERRUPT" and t.priority == 255 for t in threads)


def test_pidin_reply_blocked_thread_points_at_server_pid() -> None:
    threads = parse_pidin(fixture("pidin_qtk.txt"))
    ksh = next(t for t in threads if t.name == "ksh")
    assert ksh.state == "REPLY"
    assert ksh.blocked_on_pid == 49157
    condvar = next(t for t in threads if t.state == "CONDVAR")
    assert condvar.blocked_on_pid is None


def test_group_processes() -> None:
    procs = group_processes(parse_pidin(fixture("pidin_qtk.txt")))
    kernel = procs[0]
    assert kernel.pid == 1
    assert len(kernel.threads) > 1
    assert sum(kernel.states.values()) == len(kernel.threads)
    assert len({p.pid for p in procs}) == len(procs)


def test_pidin_ignores_garbage() -> None:
    assert parse_pidin("pidin: something went wrong\n\n  x|y|z\n") == []


def test_slog2_parses_all_lines_of_real_log() -> None:
    text = fixture("slog2info_qtk.txt")
    entries = parse_slog2(text)
    assert len(entries) == len([line for line in text.splitlines() if line.strip()])


def test_slog2_fields() -> None:
    entry = parse_slog2(fixture("slog2info_qtk.txt"))[1]
    assert entry.time == pytest.approx(1796812751.923)
    assert (entry.buffer_set, entry.pid, entry.buffer) == ("pci_server", 28676, "pci_log")
    assert (entry.tid, entry.code, entry.severity) == (1, 0, "INFO")
    assert entry.message.startswith("INFO ,1,-10,0 [28676:1]: + PCI Server v3.2 init start +")


def test_slog2_warning_level() -> None:
    warnings = [e for e in parse_slog2(fixture("slog2info_qtk.txt")) if e.severity == "WARNING"]
    assert warnings
    assert warnings[0].level == 3
    assert warnings[0].buffer_set == "devb_eide"


def test_slog2_multiline_messages_are_joined() -> None:
    line = "1796812752.240  app.42  main  1  0  SLOG2_ERROR  first line"
    entries = parse_slog2(line + "\n  second line\n")
    assert len(entries) == 1
    assert entries[0].message == "first line\n  second line"


def test_slog2_line_without_message() -> None:
    entry = parse_slog2_line("1796812752.240  app.42  main*  1  0  SLOG2_INFO")
    assert entry is not None
    assert entry.message == ""
    assert entry.buffer == "main"


@pytest.mark.parametrize(
    ("value", "level"), [("warning", 3), ("WARN", 3), ("err", 2), ("5", 5), ("debug2", 7)]
)
def test_severity_level(value: str, level: int) -> None:
    assert severity_level(value) == level


def test_severity_level_rejects_unknown_and_ambiguous() -> None:
    with pytest.raises(ValueError, match="unknown severity"):
        severity_level("loud")
    with pytest.raises(ValueError, match="ambiguous"):
        severity_level("debug")


def test_unknown_severity_is_not_hidden_by_default() -> None:
    entry = parse_slog2_line("1796812752.240  app.42  main  1  0  SLOG2_TRACE  hi")
    assert entry is not None
    assert entry.level == 7
