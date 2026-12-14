"""Turn QNX tool output (pidin, slog2info) into data.

Formats are taken from real QNX 8.0 output captured in tests/fixtures/, not from guesses.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field, replace
from typing import Any

# pidin with '|' separators: pid, tid, ppid, uid, prio+policy, state, blocked-on, thread name,
# short name, full path. Names go last because they are the only fields that may hold spaces.
PIDIN_FORMAT = "%a|%b|%e|%U|%p|%J|%B|%h|%N|%200n"
PIDIN_FIELDS = 10

# Thread states where "blocked on" is a process id (QNX message passing).
MESSAGE_STATES = frozenset({"SEND", "REPLY"})

_PRIO_RE = re.compile(r"^(\d+)([a-z]?)$")
# "Blocked" of a MUTEX-blocked thread: the mutex address, then the holder as pid-tid,
# e.g. "(0x20ccd3e010) 102035480-02".
_MUTEX_OWNER_RE = re.compile(r"^\(0x[0-9a-fA-F]+\)\s+(\d+)-(\d+)$")
_POLICIES = {"f": "FIFO", "r": "RR", "o": "OTHER", "s": "SPORADIC", "i": "INTERRUPT"}


@dataclass(frozen=True)
class ThreadInfo:
    pid: int
    tid: int
    ppid: int
    uid: int
    priority: int
    policy: str
    state: str
    blocked_on: str
    thread_name: str
    name: str
    path: str

    @property
    def blocked_on_pid(self) -> int | None:
        """The server process this thread waits on, for SEND/REPLY-blocked threads."""
        if self.state in MESSAGE_STATES and self.blocked_on.isdigit():
            return int(self.blocked_on)
        return None

    @property
    def mutex_owner(self) -> tuple[int, int] | None:
        """The (pid, tid) holding the mutex this thread waits for, for MUTEX-blocked threads."""
        if self.state != "MUTEX":
            return None
        match = _MUTEX_OWNER_RE.match(self.blocked_on)
        return (int(match.group(1)), int(match.group(2))) if match else None

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "blocked_on_pid": self.blocked_on_pid}


@dataclass
class ProcessInfo:
    pid: int
    ppid: int
    uid: int
    name: str
    path: str
    threads: list[ThreadInfo] = field(default_factory=list)

    @property
    def states(self) -> dict[str, int]:
        return dict(Counter(t.state for t in self.threads))

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "ppid": self.ppid,
            "uid": self.uid,
            "name": self.name,
            "path": self.path,
            "threads": len(self.threads),
            "states": self.states,
        }


def parse_pidin(text: str) -> list[ThreadInfo]:
    """Parse `pidin -F PIDIN_FORMAT` output. Unparseable lines are skipped."""
    threads: list[ThreadInfo] = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("|", PIDIN_FIELDS - 1)]
        if len(parts) != PIDIN_FIELDS or not parts[0].isdigit():
            continue  # header or noise
        pid, tid, ppid, uid, prio, state, blocked, tname, name, path = parts
        match = _PRIO_RE.match(prio)
        if not (tid.isdigit() and ppid.isdigit() and uid.isdigit() and match):
            continue
        threads.append(
            ThreadInfo(
                pid=int(pid),
                tid=int(tid),
                ppid=int(ppid),
                uid=int(uid),
                priority=int(match.group(1)),
                policy=_POLICIES.get(match.group(2), match.group(2) or "-"),
                state=state,
                blocked_on=blocked,
                thread_name=tname,
                name=name,
                path=_absolute(path),
            )
        )
    return threads


def group_processes(threads: list[ThreadInfo]) -> list[ProcessInfo]:
    procs: dict[int, ProcessInfo] = {}
    for t in threads:
        proc = procs.get(t.pid)
        if proc is None:
            proc = procs[t.pid] = ProcessInfo(t.pid, t.ppid, t.uid, t.name, t.path)
        proc.threads.append(t)
    return sorted(procs.values(), key=lambda p: p.pid)


def _absolute(path: str) -> str:
    # pidin drops the leading '/' from most process paths ("proc/boot/ksh").
    return path if not path or path.startswith("/") else "/" + path


# -- slog2info --------------------------------------------------------------------------

SLOG2INFO_ARGS = ("-f", "-S", "-t")  # epoch timestamps, severity names, thread ids

SEVERITIES = ("SHUTDOWN", "CRITICAL", "ERROR", "WARNING", "NOTICE", "INFO", "DEBUG1", "DEBUG2")

# The buffer column is empty on the "-----ONLINE-----" marker lines that live mode (-w/-W)
# prints when a buffer set appears. Real output: tests/fixtures/slog2info_follow.txt
_SLOG_RE = re.compile(
    r"^(?P<time>\d+\.\d+)\s+(?P<bufset>\S+)\s+(?:(?P<buffer>\S+?)(?P<star>\*?)\s+)?"
    r"(?P<tid>\d+)\s+(?P<code>\d+)\s+SLOG2_(?P<sev>[A-Z0-9]+)(?: {1,2}(?P<msg>.*))?$"
)
# Buffer set column: "<name>.<pid>", or "<name>.<pid>..<n>" for a process's extra buffer sets.
_BUFSET_RE = re.compile(r"^(?P<name>.+?)\.(?P<pid>\d+)(?:\.\.\d+)?$")
_ONLINE_MARKER = "-----ONLINE-----"


@dataclass(frozen=True)
class LogEntry:
    time: float
    buffer_set: str
    pid: int | None
    buffer: str
    tid: int
    code: int
    severity: str
    message: str

    @property
    def level(self) -> int:
        """0 (SHUTDOWN) .. 7 (DEBUG2); lower is more severe. Unknown names count as 7 so the
        default filter (everything) still shows them."""
        if self.severity in SEVERITIES:
            return SEVERITIES.index(self.severity)
        return len(SEVERITIES) - 1

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "level": self.level}


_MARKER = object()  # a line slog2info prints that is not a log entry


def _parse_line(line: str) -> LogEntry | object | None:
    """An entry, _MARKER, or None for text that continues the previous entry."""
    match = _SLOG_RE.match(line.rstrip("\r\n"))
    if not match:
        return None
    message = (match["msg"] or "").rstrip()
    if match["buffer"] is None and message == _ONLINE_MARKER:
        return _MARKER
    bufset = _BUFSET_RE.match(match["bufset"])
    return LogEntry(
        time=float(match["time"]),
        buffer_set=bufset["name"] if bufset else match["bufset"],
        pid=int(bufset["pid"]) if bufset else None,
        buffer=match["buffer"] or "",
        tid=int(match["tid"]),
        code=int(match["code"]),
        severity=match["sev"],
        message=message,
    )


def parse_slog2_line(line: str) -> LogEntry | None:
    entry = _parse_line(line)
    return entry if isinstance(entry, LogEntry) else None


def iter_slog2(lines: Iterable[str], *, merge: bool = True) -> Iterator[LogEntry]:
    """Entries from `slog2info -f -S -t` lines; marker lines are dropped.

    A line that does not start an entry continues the previous one. With merge=True it is
    appended to that entry's message (needs the next line before yielding, so use it for
    snapshots). With merge=False it is yielded at once as its own entry with the same header,
    which suits live streaming.
    """
    last: LogEntry | None = None
    for line in lines:
        parsed = _parse_line(line)
        if parsed is _MARKER:
            continue
        if isinstance(parsed, LogEntry):
            if merge and last is not None:
                yield last
            last = parsed
            if not merge:
                yield parsed
        elif last is not None and line.strip():
            text = line.rstrip()
            if merge:
                last = replace(last, message=f"{last.message}\n{text}")
            else:
                yield replace(last, message=text)
    if merge and last is not None:
        yield last


def parse_slog2(text: str) -> list[LogEntry]:
    """Parse a `slog2info -f -S -t` snapshot; multi-line messages are joined."""
    return list(iter_slog2(text.splitlines()))


def severity_level(name: str) -> int:
    """Accepts 'warning', 'WARNING', 'warn' or a number 0-7."""
    value = name.strip().upper()
    if value.isdigit() and int(value) < len(SEVERITIES):
        return int(value)
    if value in SEVERITIES:
        return SEVERITIES.index(value)
    matches = [i for i, sev in enumerate(SEVERITIES) if value and sev.startswith(value)]
    if len(matches) == 1:
        return matches[0]
    choices = ", ".join(SEVERITIES).lower()
    if matches:
        raise ValueError(f"severity {name!r} is ambiguous; use one of {choices}")
    raise ValueError(f"unknown severity {name!r}; use one of {choices}")


# -- librcheck ---------------------------------------------------------------------------
# librcheck (LD_PRELOAD=librcheck.so, MALLOC_FILE=...) writes an undocumented event stream, one
# `EV={...}` per line followed by a line `E`. We need two kinds: where each binary's code was
# loaded (to turn addresses into offsets) and the leaks found at exit.
# Real output: tests/fixtures/rcheck_leaky_traced.txt

_RCHECK_LIB_RE = re.compile(
    r"^EV=\{\d+,[^}]*?,LIB,\d+,type=load,lib=\{file=\"(?P<file>[^\"]*)\","
    r"text=(?P<text>0x[0-9a-f]+),sz=(?P<sz>\d+)\}\}$"
)
_RCHECK_LEAK_RE = re.compile(
    r"^EV=\{\d+,[^}]*?,LEAK,\d+,dh=\{uptr=(?P<ptr>0x[0-9a-f]+),fn=(?P<fn>\w+),"
    r"sz=\d+,usz=(?P<usz>\d+)(?:,flag=\{[^}]*\})?(?:,bt=\{(?P<bt>[0-9a-fx,]*)\})?\}\}$"
)


@dataclass(frozen=True)
class LoadedObject:
    file: str
    base: int
    size: int


@dataclass(frozen=True)
class RcheckLeak:
    address: int
    function: str  # the allocator: malloc, calloc, realloc, ...
    size: int  # bytes the program asked for
    stack: tuple[int, ...]  # return addresses, innermost first (empty without tracing)


@dataclass
class RcheckReport:
    objects: list[LoadedObject] = field(default_factory=list)
    leaks: list[RcheckLeak] = field(default_factory=list)


def parse_rcheck(lines: Iterable[str]) -> RcheckReport:
    report = RcheckReport()
    for raw in lines:
        line = raw.strip()
        if not line.startswith("EV={"):
            continue
        if ",LIB," in line:
            lib = _RCHECK_LIB_RE.match(line)
            if lib:
                report.objects.append(
                    LoadedObject(lib["file"], int(lib["text"], 16), int(lib["sz"]))
                )
        elif ",LEAK," in line:
            leak = _RCHECK_LEAK_RE.match(line)
            if leak:
                stack = tuple(int(a, 16) for a in (leak["bt"] or "").split(",") if a)
                report.leaks.append(
                    RcheckLeak(int(leak["ptr"], 16), leak["fn"], int(leak["usz"]), stack)
                )
    return report


# -- AddressSanitizer / UndefinedBehaviorSanitizer -----------------------------------------
# Reports are written to stderr. ASan: "==PID==ERROR: AddressSanitizer: <kind> ..." up to its
# "SUMMARY:" line; UBSan: "file:line:col: runtime error: <message>". Both list stack frames as
# "#0 0x8049538  (/path/prog+0x1538)" (no symbols on QNX: there is no symbolizer on the target).
# Real output: tests/fixtures/asan_uaf.txt, asan_overflow.txt, ubsan_signed.txt

_ASAN_START_RE = re.compile(r"^==\d+==ERROR: (?P<tool>\w+Sanitizer): (?P<kind>[\w-]+)(?P<rest>.*)$")
_UBSAN_RE = re.compile(r"^(?P<loc>\S+:\d+:\d+): runtime error: (?P<message>.+)$")
_SAN_FRAME_RE = re.compile(
    r"^\s*#\d+ 0x[0-9a-f]+\s+(?:in (?P<fn>\S+)\s+)?\((?P<module>[^()+]+)\+(?P<offset>0x[0-9a-f]+)\)"
)
MAX_SANITIZER_REPORT = 200  # lines kept per finding (ASan's shadow-byte map is long)


@dataclass(frozen=True)
class SanitizerFrame:
    module: str  # path on the target
    offset: int


@dataclass
class SanitizerFinding:
    tool: str  # AddressSanitizer or UndefinedBehaviorSanitizer
    kind: str  # e.g. heap-use-after-free, or the UBSan message
    location: str = ""  # UBSan's file:line:col
    stack: list[SanitizerFrame] = field(default_factory=list)  # the first stack of the report
    report: list[str] = field(default_factory=list)


def parse_sanitizers(text: str) -> list[SanitizerFinding]:
    findings: list[SanitizerFinding] = []
    current: SanitizerFinding | None = None
    in_first_stack = False
    for line in text.splitlines():
        asan = _ASAN_START_RE.match(line)
        ubsan = None if asan else _UBSAN_RE.match(line)
        if asan:
            current = SanitizerFinding(asan["tool"], asan["kind"])
        elif ubsan:
            current = SanitizerFinding("UndefinedBehaviorSanitizer", ubsan["message"], ubsan["loc"])
        if asan or ubsan:
            assert current is not None  # noqa: S101 - set just above; narrows the type
            findings.append(current)
            current.report.append(line)
            in_first_stack = True
            continue
        if current is None:
            continue
        frame = _SAN_FRAME_RE.match(line)
        if frame and in_first_stack:
            current.stack.append(SanitizerFrame(frame["module"], int(frame["offset"], 16)))
        elif current.stack and not frame:
            in_first_stack = False  # the first stack ended; later ones are free/alloc sites
        if current.tool == "UndefinedBehaviorSanitizer" and not frame:
            current = None  # UBSan reports end where their stack ends
            continue
        if len(current.report) < MAX_SANITIZER_REPORT:
            current.report.append(line)
        if line.startswith("SUMMARY: "):
            current = None
    return findings


# -- pidin info, df -------------------------------------------------------------------------

# "CPU:X86_64 Release:8.0.0  FreeMem:7917MB/8191MB BootTime:..."
# Real output: tests/fixtures/pidin_info.txt
_PIDIN_INFO_RE = re.compile(
    r"CPU:(?P<cpu>\S+)\s+Release:(?P<release>\S+)\s+FreeMem:(?P<free>\d+)MB/(?P<total>\d+)MB"
)


@dataclass(frozen=True)
class SystemInfo:
    cpu: str  # X86_64 or AARCH64
    release: str  # e.g. 8.0.0
    free_mb: int
    total_mb: int


def parse_pidin_info(text: str) -> SystemInfo | None:
    match = _PIDIN_INFO_RE.search(text)
    if not match:
        return None
    return SystemInfo(match["cpu"], match["release"], int(match["free"]), int(match["total"]))


def parse_df_available_kb(text: str) -> int | None:
    """Free space in KB from `df -k <path>` (one line: device, total, used, free, %, mount).

    QNX's df prints no header for `df -k`. Real output: tests/fixtures/df_k_tmp.txt
    """
    for line in reversed(text.splitlines()):
        words = line.split()
        if len(words) >= 6 and words[3].isdigit() and words[4].endswith("%"):
            return int(words[3])
    return None
