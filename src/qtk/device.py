"""Device commands that work on any QNX target over a Transport."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from qtk.errors import QtkError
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
    prepare = transport.run(f"mkdir -p {quote(options.remote_dir)}")
    if prepare.returncode != 0:
        raise QtkError(f"cannot create {options.remote_dir} on target: {prepare.stderr.strip()}")
    transport.push(binary, remote_binary)
    chmod = transport.run(f"chmod +x {quote(remote_binary)}")
    if chmod.returncode != 0:
        raise QtkError(f"cannot make {remote_binary} executable: {chmod.stderr.strip()}")
    return transport.run(
        build_run_command(remote_binary, options), stream=stream, timeout=options.timeout
    )
