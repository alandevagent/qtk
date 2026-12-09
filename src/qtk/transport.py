"""The only place qtk talks to a target: system OpenSSH (`ssh`, `scp`) via subprocess.

Everything else depends on the `Transport` protocol so unit tests can use a fake.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from qtk.errors import QtkError
from qtk.target import Target

SSH_CONNECT_FAILED = 255  # OpenSSH's exit code when it cannot connect or authenticate


@dataclass(frozen=True)
class RunResult:
    """Outcome of a remote command. stdout/stderr are empty when output was streamed."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


class Transport(Protocol):
    target: Target

    def run(
        self, command: str, *, stream: bool = False, timeout: float | None = None
    ) -> RunResult: ...

    def interactive(self, command: str | None = None) -> int: ...

    def lines(self, command: str) -> Iterator[str]:
        """Yield the command's stdout line by line as it arrives (for live logs)."""
        ...

    def push(self, local: Path, remote: str) -> None: ...

    def pull(self, remote: str, local: Path) -> None: ...


def quote(*parts: str) -> str:
    """Join arguments into one command line for the target's POSIX shell."""
    return " ".join(shlex.quote(p) for p in parts)


class SshTransport:
    """Runs commands and copies files with the host's OpenSSH client."""

    def __init__(self, target: Target, *, connect_timeout: int = 10) -> None:
        self.target = target
        self.connect_timeout = connect_timeout

    # -- argument building (pure, unit-tested) ---------------------------------

    def _common_options(self) -> list[str]:
        opts = ["-o", f"ConnectTimeout={self.connect_timeout}"]
        if self.target.key:
            opts += ["-i", self.target.key]
        for option in self.target.ssh_options:
            opts += ["-o", option]
        return opts

    def _destination(self) -> str:
        return f"{self.target.user}@{self.target.host}"

    def ssh_args(self, command: str | None, *, tty: bool = False) -> list[str]:
        args = ["ssh", "-p", str(self.target.port), *self._common_options()]
        args += ["-t"] if tty else ["-o", "BatchMode=yes", "-T"]
        args.append(self._destination())
        if command is not None:
            args.append(command)
        return args

    def scp_args(self, sources: list[str], dest: str, *, recursive: bool) -> list[str]:
        args = ["scp", "-P", str(self.target.port), "-o", "BatchMode=yes", "-q"]
        args += self._common_options()
        if recursive:
            args.append("-r")
        return [*args, *sources, dest]

    def remote_path(self, path: str) -> str:
        return f"{self._destination()}:{path}"

    # -- operations ---------------------------------------------------------------

    def run(self, command: str, *, stream: bool = False, timeout: float | None = None) -> RunResult:
        # stdin is always closed: otherwise ssh swallows the caller's stdin (e.g. the rest of a
        # shell script or a `while read` loop that invokes qtk). Found on a real QNX run.
        args = self.ssh_args(command)
        try:
            if stream:
                streamed = subprocess.run(
                    args, stdin=subprocess.DEVNULL, timeout=timeout, check=False
                )
                result = RunResult(streamed.returncode)
            else:
                proc = subprocess.run(
                    args,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                )
                result = RunResult(proc.returncode, proc.stdout, proc.stderr)
        except FileNotFoundError:
            raise QtkError("ssh not found; install OpenSSH") from None
        except subprocess.TimeoutExpired:
            raise QtkError(f"command timed out after {timeout}s on {self.target.name}") from None
        if result.returncode == SSH_CONNECT_FAILED:
            detail = result.stderr.strip().splitlines()[-1:] or ["see ssh output above"]
            raise QtkError(
                f"cannot reach target {self.target.name} ({self.target.host}): {detail[0]}"
            )
        return result

    def interactive(self, command: str | None = None) -> int:
        """Run with the caller's stdin/stdout; ask for a tty only when we have one."""
        _require("ssh")
        tty = sys.stdin.isatty()
        return subprocess.run(self.ssh_args(command, tty=tty), check=False).returncode

    def lines(self, command: str) -> Iterator[str]:
        _require("ssh")
        proc = subprocess.Popen(
            self.ssh_args(command),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert proc.stdout is not None  # noqa: S101 - guaranteed by stdout=PIPE
        stopped_by_us = False
        try:
            yield from proc.stdout
        finally:
            if proc.poll() is None:
                stopped_by_us = True
                proc.terminate()
            try:
                _, stderr = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                _, stderr = proc.communicate()
        # Only reached when the output ended on its own (not when the caller stopped reading).
        detail = (stderr or "").strip().splitlines()[-1:]
        if proc.returncode == SSH_CONNECT_FAILED:
            raise QtkError(
                f"cannot reach target {self.target.name} ({self.target.host}): "
                f"{detail[0] if detail else 'connection failed'}"
            )
        if proc.returncode != 0 and not stopped_by_us:
            reason = detail[0] if detail else f"exit code {proc.returncode}"
            raise QtkError(f"remote command failed on {self.target.name}: {reason}")

    def push(self, local: Path, remote: str) -> None:
        if not local.exists():
            raise QtkError(f"no such file: {local}")
        self._scp([str(local)], self.remote_path(remote), recursive=local.is_dir())

    def pull(self, remote: str, local: Path) -> None:
        self._scp([self.remote_path(remote)], str(local), recursive=True)

    def _scp(self, sources: list[str], dest: str, *, recursive: bool) -> None:
        _require("scp")
        proc = subprocess.run(
            self.scp_args(sources, dest, recursive=recursive),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            message = proc.stderr.strip() or f"scp exited with {proc.returncode}"
            raise QtkError(f"copy failed: {message}")


def _require(tool: str) -> None:
    if shutil.which(tool) is None:
        raise QtkError(f"{tool} not found; install OpenSSH")
