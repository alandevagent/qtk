"""Device commands that work on any QNX target over a Transport."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from qtk.errors import QtkError
from qtk.parsers import (
    PIDIN_FORMAT,
    SLOG2INFO_ARGS,
    LogEntry,
    ThreadInfo,
    iter_slog2,
    parse_pidin,
    parse_slog2,
)
from qtk.transport import RunResult, Transport, quote

REMOTE_WORKDIR = "/tmp/qtk"  # noqa: S108 - scratch dir on the target, not the host
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class RunOptions:
    args: Sequence[str] = ()
    env: Mapping[str, str] | None = None
    cwd: str | None = None
    remote_dir: str = REMOTE_WORKDIR
    keep: bool = False
    timeout: float | None = None


PIDIN_COMMAND = f"pidin -F {quote(PIDIN_FORMAT)}"


def run_checked(transport: Transport, command: str, what: str) -> RunResult:
    """Run a helper command on the target; raise `what: <reason>` if it fails."""
    result = transport.run(command)
    if result.returncode != 0:
        reason = result.stderr.strip() or f"exit code {result.returncode}"
        raise QtkError(f"{what}: {reason}")
    return result


def push(transport: Transport, local: Path, remote: str) -> str:
    """Copy a file or directory to the target. Returns the remote path written."""
    if remote.endswith("/"):
        remote = posixpath.join(remote, local.name)
    transport.push(local, remote)
    return remote


def pull(transport: Transport, remote: str, local: Path) -> Path:
    """Copy a file or directory from the target. Returns the local path written."""
    if local.is_dir():
        local = local / posixpath.basename(remote.rstrip("/"))
    transport.pull(remote, local)
    return local


def build_run_command(remote_binary: str, options: RunOptions) -> str:
    """The shell line that runs a pushed binary on the target, exit code preserved."""
    for name in options.env or {}:
        if not _ENV_NAME_RE.match(name):
            raise QtkError(f"invalid environment variable name: {name!r}")
    env = [f"{name}={quote(value)}" for name, value in (options.env or {}).items()]
    workdir = options.cwd or posixpath.dirname(remote_binary)
    program = " ".join([*env, quote(remote_binary, *options.args)])
    line = f"cd {quote(workdir)} && {program}"
    if options.keep:
        return line
    # Run, remember the exit code, clean up, then exit with the program's code.
    return f"{line}; rc=$?; rm -f {quote(remote_binary)}; exit $rc"


def run(
    transport: Transport, binary: Path, options: RunOptions, *, stream: bool = True
) -> RunResult:
    """Copy `binary` to the target, run it, and return its result."""
    if not binary.is_file():
        raise QtkError(f"no such file: {binary}")
    remote_binary = posixpath.join(options.remote_dir, binary.name)
    # Remove any old copy first: on QNX 8.0, overwriting a binary that was recently run fails
    # ("scp: dest open ... Failure"), while unlinking it and copying anew works.
    run_checked(
        transport,
        f"mkdir -p {quote(options.remote_dir)} && rm -f {quote(remote_binary)}",
        f"cannot prepare {options.remote_dir} on target",
    )
    transport.push(binary, remote_binary)
    run_checked(
        transport, f"chmod +x {quote(remote_binary)}", f"cannot make {remote_binary} executable"
    )
    return transport.run(
        build_run_command(remote_binary, options), stream=stream, timeout=options.timeout
    )


# -- ps -----------------------------------------------------------------------------------


def ps(transport: Transport) -> list[ThreadInfo]:
    """Every thread on the target, from pidin."""
    threads = parse_pidin(run_checked(transport, PIDIN_COMMAND, "pidin failed").stdout)
    if not threads:
        raise QtkError("pidin returned no threads; is this a QNX target?")
    return threads


# -- logs ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class LogFilter:
    max_level: int = 7  # show this severity and more severe (0 = SHUTDOWN .. 7 = DEBUG2)
    pattern: re.Pattern[str] | None = None
    pid: int | None = None

    def accepts(self, entry: LogEntry) -> bool:
        if entry.level > self.max_level:
            return False
        if self.pid is not None and entry.pid != self.pid:
            return False
        if self.pattern is None:
            return True
        haystack = f"{entry.buffer_set} {entry.buffer} {entry.message}"
        return self.pattern.search(haystack) is not None


def slog2info_command(
    *, buffers: Sequence[str] = (), follow: bool = False, history: bool = True
) -> str:
    args = ["slog2info", *SLOG2INFO_ARGS]
    if follow:
        args.append("-w" if history else "-W")
    for name in buffers:
        args += ["-b", name]
    return quote(*args)


def logs(
    transport: Transport, log_filter: LogFilter, *, buffers: Sequence[str] = ()
) -> list[LogEntry]:
    """A snapshot of the system log."""
    result = run_checked(transport, slog2info_command(buffers=buffers), "slog2info failed")
    return [e for e in parse_slog2(result.stdout) if log_filter.accepts(e)]


def follow_logs(
    transport: Transport,
    log_filter: LogFilter,
    *,
    buffers: Sequence[str] = (),
    history: bool = False,
) -> Iterator[LogEntry]:
    """Live log entries as they are written (slog2info -w/-W)."""
    command = slog2info_command(buffers=buffers, follow=True, history=history)
    for entry in iter_slog2(transport.lines(command), merge=False):
        if log_filter.accepts(entry):
            yield entry
