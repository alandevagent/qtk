"""`qtk sanitize`: run an AddressSanitizer/UBSan build on the target and report what it finds.

What it takes on QNX 8.0 (all verified on the VM, see the qnx-target skill):
- the runtime libraries ship in the SDK, not on targets: we copy libasan/libubsan to
  /tmp/qtk/lib once and point LD_LIBRARY_PATH there;
- ASan refuses to start with ASLR on, so the program runs under `on -ad`;
- ASan needs 3 GB of RAM or more on the target;
- there is no symbolizer on the target, so stacks are module+offset; we resolve the program's
  frames with the SDK's addr2line on the host.
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qtk import device, junit, sdk
from qtk.cores import parse_ls
from qtk.errors import QtkError
from qtk.parsers import SanitizerFinding, parse_sanitizers
from qtk.transport import Transport, quote

LIB_DIR = posixpath.join(device.REMOTE_WORKDIR, "lib")
RUNTIMES = {b"libasan.so": "libasan.so.8", b"libubsan.so": "libubsan.so.1"}
ASAN_EXIT = 86  # ASAN_OPTIONS=exitcode=86 tells an ASan report from the program's own codes
_RAM_HINT = "needs at least 3G of RAM"


@dataclass(frozen=True)
class SanitizeOptions:
    args: Sequence[str] = ()
    env: Mapping[str, str] | None = None
    timeout: float = 300.0


@dataclass
class Finding:
    tool: str
    kind: str
    location: str
    stack: list[str]
    report: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "kind": self.kind,
            "location": self.location,
            "stack": self.stack,
            "report": self.report,
        }

    def headline(self) -> str:
        where = self.location or (self.stack[0] if self.stack else "")
        return f"{self.tool}: {self.kind}" + (f" at {where}" if where else "")


@dataclass
class SanitizeResult:
    binary: str
    returncode: int
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    stdout: str = ""
    stderr: str = ""

    @property
    def passed(self) -> bool:
        return self.returncode == 0 and not self.findings

    def to_dict(self) -> dict[str, Any]:
        return {
            "binary": self.binary,
            "exit_code": self.returncode,
            "passed": self.passed,
            "findings": [f.to_dict() for f in self.findings],
            "notes": self.notes,
        }

    def junit_case(self) -> junit.Case:
        if self.passed:
            return junit.Case("sanitize", self.binary, "passed")
        if self.findings:
            message = self.findings[0].headline()
            if len(self.findings) > 1:
                message += f" (and {len(self.findings) - 1} more)"
            detail = "\n\n".join(f.report for f in self.findings)
            return junit.Case("sanitize", self.binary, "failed", 0.0, message, detail)
        tail = "\n".join((self.stdout + self.stderr).splitlines()[-40:])
        return junit.Case(
            "sanitize", self.binary, "failed", 0.0, f"exit code {self.returncode}", tail
        )


def runtimes_needed(binary: Path) -> list[str]:
    """The sanitizer runtime libraries the binary links (its DT_NEEDED names)."""
    data = binary.read_bytes()
    return [soname for marker, soname in RUNTIMES.items() if marker in data]


def install_runtimes(transport: Transport, binary: Path, sonames: list[str]) -> None:
    """Copy the SDK's runtime libraries to the target unless the same size is already there."""
    transport.run(f"mkdir -p {quote(LIB_DIR)}")
    for soname in sonames:
        local = sdk.target_lib(soname, binary)
        remote = posixpath.join(LIB_DIR, soname)
        listed = parse_ls(transport.run(f"ls -ln {quote(remote)}").stdout)
        if listed and listed[0][1] == local.stat().st_size:
            continue
        transport.run(f"rm -f {quote(remote)}")
        transport.push(local, remote)


def run(
    transport: Transport,
    binary: Path,
    options: SanitizeOptions,
    *,
    runner: sdk.Runner = sdk.run_tool,
    addr2line: str | None = None,
) -> SanitizeResult:
    if not binary.is_file():
        raise QtkError(f"no such file: {binary}")
    sonames = runtimes_needed(binary)
    if not sonames:
        raise QtkError(
            f"{binary.name} is not linked with a sanitizer runtime; build with "
            "-fsanitize=address,undefined and link -lasan -lubsan (qcc does not add them)"
        )
    install_runtimes(transport, binary, sonames)
    asan = "libasan.so.8" in sonames
    env = {
        "LD_LIBRARY_PATH": LIB_DIR,
        "ASAN_OPTIONS": f"exitcode={ASAN_EXIT}",
        "UBSAN_OPTIONS": "print_stacktrace=1",
        **(options.env or {}),
    }
    if options.env and "LD_LIBRARY_PATH" in options.env:  # keep the runtimes findable
        env["LD_LIBRARY_PATH"] = f"{LIB_DIR}:{options.env['LD_LIBRARY_PATH']}"
    with device.staging(transport) as remote_dir:
        run_result = device.run(
            transport,
            binary,
            device.RunOptions(
                args=options.args,
                env=env,
                remote_dir=remote_dir,
                keep=True,
                target_timeout=options.timeout,
                timeout=options.timeout + 60,
                prefix=("on", "-ad") if asan else (),  # ASan on QNX needs ASLR off
            ),
            stream=False,
        )
    if _RAM_HINT in run_result.stderr:
        raise QtkError("AddressSanitizer needs at least 3 GB of RAM on the target")
    result = SanitizeResult(
        binary.name, run_result.returncode, stdout=run_result.stdout, stderr=run_result.stderr
    )
    if run_result.returncode == device.TIMED_OUT:
        result.notes.append(f"timed out after {options.timeout:g}s")
    result.findings = findings(
        run_result.stderr, binary, runner=runner, addr2line=addr2line, notes=result.notes
    )
    return result


def findings(
    stderr: str,
    binary: Path,
    *,
    runner: sdk.Runner = sdk.run_tool,
    addr2line: str | None = None,
    notes: list[str],
) -> list[Finding]:
    """The sanitizer reports in a program's stderr, with its own frames symbolised.

    Problems symbolising are added to `notes` instead of raised.
    """
    found = parse_sanitizers(stderr)
    names = _symbols(found, binary, runner, addr2line, notes)
    result: list[Finding] = []
    for item in found:
        stack = [
            _frame(posixpath.basename(f.module), f.offset, _call(i, f.offset), names, binary.name)
            for i, f in enumerate(item.stack)
        ]
        result.append(Finding(item.tool, item.kind, item.location, stack, "\n".join(item.report)))
    return result


def _symbols(
    found: list[SanitizerFinding],
    binary: Path,
    runner: sdk.Runner,
    addr2line: str | None,
    notes: list[str],
) -> dict[int, tuple[str, str]]:
    offsets = [
        _call(i, f.offset)
        for item in found
        for i, f in enumerate(item.stack)
        if posixpath.basename(f.module) == binary.name
    ]
    if not offsets:
        return {}
    try:
        return sdk.addr2line(binary, offsets, explicit=addr2line, runner=runner)
    except QtkError as exc:
        notes.append(f"stacks not symbolised: {exc}")
        return {}


def _call(index: int, offset: int) -> int:
    """Where to look a frame up: frames after #0 are return addresses, the instruction after
    the call, which may already belong to the next source line."""
    return offset - 1 if index > 0 and offset > 0 else offset


def _frame(
    module: str, offset: int, lookup: int, names: dict[int, tuple[str, str]], program: str
) -> str:
    where = f"{module}+{offset:#x}"
    if module == program and lookup in names:
        function, location = names[lookup]
        return f"{function} ({location or where})"
    return where
