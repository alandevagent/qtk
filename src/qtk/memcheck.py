"""`qtk memcheck`: run a program on the target under QNX's librcheck and report its leaks.

librcheck ships with QNX (the IDE's Memory Analysis uses it) but has no command-line front end.
We preload it, have it write its event stream into the run's staging folder, pull that back and
turn each leak's stack into function, file and line with the SDK's addr2line on the host.
"""

from __future__ import annotations

import posixpath
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qtk import device, junit, sdk
from qtk.errors import QtkError
from qtk.parsers import LoadedObject, RcheckLeak, parse_rcheck
from qtk.transport import Transport

REPORT = "rcheck.txt"
MAX_REPORT_BYTES = 256 * 1024 * 1024


@dataclass(frozen=True)
class MemcheckOptions:
    args: Sequence[str] = ()
    env: Mapping[str, str] | None = None
    timeout: float = 300.0
    depth: int = 8  # stack frames recorded per allocation


@dataclass(frozen=True)
class Frame:
    address: int
    module: str  # file name of the binary or library the address is in
    offset: int
    function: str = ""
    location: str = ""  # file:line when known

    def __str__(self) -> str:
        where = f"{self.module}+{self.offset:#x}"
        if self.function:
            return f"{self.function} ({self.location or where})"
        return where


@dataclass
class LeakSite:
    """Leaks with the same allocating stack, added up."""

    stack: list[Frame]
    count: int = 0
    bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "bytes": self.bytes,
            "stack": [
                {
                    "address": hex(f.address),
                    "module": f.module,
                    "offset": hex(f.offset),
                    "function": f.function,
                    "location": f.location,
                }
                for f in self.stack
            ],
        }


@dataclass
class MemcheckResult:
    binary: str
    returncode: int
    sites: list[LeakSite] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    stdout: str = ""
    stderr: str = ""

    @property
    def leaked_bytes(self) -> int:
        return sum(s.bytes for s in self.sites)

    @property
    def leak_count(self) -> int:
        return sum(s.count for s in self.sites)

    @property
    def timed_out(self) -> bool:
        return self.returncode == device.TIMED_OUT

    def to_dict(self) -> dict[str, Any]:
        return {
            "binary": self.binary,
            "exit_code": self.returncode,
            "timed_out": self.timed_out,
            "leaks": self.leak_count,
            "leaked_bytes": self.leaked_bytes,
            "sites": [s.to_dict() for s in self.sites],
            "notes": self.notes,
        }

    def junit_case(self, *, fail_on_leak: bool) -> junit.Case:
        detail = "\n\n".join(describe(site) for site in self.sites)
        if self.timed_out:
            return junit.Case("memcheck", self.binary, "error", 0.0, "timed out", detail)
        if self.returncode != 0:
            return junit.Case(
                "memcheck", self.binary, "failed", 0.0, f"exit code {self.returncode}", detail
            )
        if self.sites and fail_on_leak:
            plural = "" if self.leak_count == 1 else "s"
            message = f"{self.leak_count} leak{plural}, {self.leaked_bytes} bytes"
            return junit.Case("memcheck", self.binary, "failed", 0.0, message, detail)
        return junit.Case("memcheck", self.binary, "passed", 0.0, output=detail)


def describe(site: LeakSite) -> str:
    head = f"{site.bytes} bytes in {site.count} block{'s' if site.count != 1 else ''}"
    return "\n".join([head, *(f"  at {frame}" for frame in site.stack)])


def run(
    transport: Transport,
    binary: Path,
    options: MemcheckOptions,
    *,
    runner: sdk.Runner = sdk.run_tool,
    addr2line: str | None = None,
) -> MemcheckResult:
    if not binary.is_file():
        raise QtkError(f"no such file: {binary}")
    with device.staging(transport) as remote_dir, tempfile.TemporaryDirectory() as tmp:
        report = posixpath.join(remote_dir, REPORT)
        env = {
            "LD_PRELOAD": "librcheck.so",
            "MALLOC_FILE": report,
            "MALLOC_DUMP_LEAKS": "1",
            "MALLOC_START_TRACING": "1",  # without it leaks carry no stack
            "MALLOC_TRACEBTDEPTH": str(options.depth),
            **(options.env or {}),
        }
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
            ),
            stream=False,
        )
        result = MemcheckResult(
            binary.name,
            run_result.returncode,
            stdout=run_result.stdout,
            stderr=run_result.stderr,
        )
        local = Path(tmp) / REPORT
        try:
            transport.pull(report, local)
        except QtkError:
            result.notes.append("librcheck wrote no report (is librcheck.so on the target?)")
            return result
        if local.stat().st_size > MAX_REPORT_BYTES:
            raise QtkError(f"librcheck report is over {MAX_REPORT_BYTES >> 20} MB; not read")
        with local.open(encoding="utf-8", errors="replace") as lines:
            parsed = parse_rcheck(lines)
    result.sites = _group(parsed.leaks, parsed.objects)
    _symbolise(result, binary, runner, addr2line)
    return result


def _module(objects: Sequence[LoadedObject], address: int) -> LoadedObject | None:
    """The loaded object an address belongs to: the one loaded nearest below it."""
    below = [o for o in objects if o.base <= address]
    return max(below, key=lambda o: o.base) if below else None


def _group(leaks: Sequence[RcheckLeak], objects: Sequence[LoadedObject]) -> list[LeakSite]:
    sites: dict[tuple[int, ...], LeakSite] = {}
    for leak in leaks:
        site = sites.get(leak.stack)
        if site is None:
            frames = []
            for address in leak.stack:
                obj = _module(objects, address)
                module = posixpath.basename(obj.file) if obj else "?"
                frames.append(Frame(address, module, address - obj.base if obj else address))
            site = sites[leak.stack] = LeakSite(frames)
        site.count += 1
        site.bytes += leak.size
    return sorted(sites.values(), key=lambda s: s.bytes, reverse=True)


def _symbolise(
    result: MemcheckResult, binary: Path, runner: sdk.Runner, addr2line: str | None
) -> None:
    """Fill in function and file:line for frames in the program (and in SDK libraries)."""
    files: dict[str, Path] = {binary.name: binary}
    for folder in sdk.target_lib_dirs(binary):
        for site in result.sites:
            for frame in site.stack:
                candidate = folder / frame.module
                if frame.module not in files and candidate.is_file():
                    files[frame.module] = candidate
    wanted: dict[str, list[int]] = {}
    for site in result.sites:
        for frame in site.stack:
            if frame.module in files:
                wanted.setdefault(frame.module, []).append(frame.offset)
    if not wanted:
        return
    try:
        tool = sdk.find_tool(sdk.tool_name("addr2line", binary), addr2line, option="--addr2line")
    except QtkError as exc:
        result.notes.append(f"stacks not symbolised: {exc}")
        return
    names: dict[tuple[str, int], tuple[str, str]] = {}
    for module, offsets in wanted.items():
        unique = sorted(set(offsets))
        proc = runner([tool, "-f", "-C", "-e", str(files[module]), *(hex(o) for o in unique)])
        out = proc.stdout.splitlines()
        if proc.returncode != 0 or len(out) != 2 * len(unique):
            result.notes.append(f"addr2line failed for {module}")
            continue
        for i, offset in enumerate(unique):
            function, location = out[2 * i], out[2 * i + 1]
            if function != "??":
                names[(module, offset)] = (function, "" if location.startswith("??") else location)
    for site in result.sites:
        site.stack = [
            Frame(f.address, f.module, f.offset, *names.get((f.module, f.offset), ("", "")))
            for f in site.stack
        ]
