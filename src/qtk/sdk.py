"""QNX SDK pieces on the host: tools such as gdb, addr2line and gcov, and target libraries.

They are found the way the SDK's qnxsdp-env.sh sets things up: on PATH, else under $QNX_HOST
(tools) and $QNX_TARGET (libraries).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from qtk.errors import QtkError

# ELF e_machine -> (tool prefix, $QNX_TARGET directory). Only the architectures QNX 8.0 ships.
_MACHINES = {62: ("ntox86_64", "x86_64"), 183: ("ntoaarch64", "aarch64le")}
_DEFAULT_MACHINE = 62

Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def run_tool(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a host tool and capture its output (the default Runner; tests inject their own)."""
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise QtkError(f"{Path(args[0]).name} timed out") from None


def _machine(binary: Path | None) -> int:
    if binary is None:
        return _DEFAULT_MACHINE
    try:
        with binary.open("rb") as f:
            header = f.read(20)
    except OSError as exc:
        raise QtkError(f"cannot read {binary}: {exc.strerror}") from None
    if header[:4] != b"\x7fELF" or len(header) < 20:
        raise QtkError(f"{binary} is not an ELF binary")
    machine = int.from_bytes(header[18:20], "little")
    if machine not in _MACHINES:
        raise QtkError(f"{binary} is not built for a QNX 8.0 architecture (ELF machine {machine})")
    return machine


_CPUS = {"X86_64": 62, "AARCH64": 183}  # `pidin info` CPU field -> ELF machine


def for_cpu(cpu: str) -> tuple[str, str] | None:
    """(tool prefix, $QNX_TARGET folder) for a CPU as `pidin info` names it, e.g. X86_64."""
    machine = _CPUS.get(cpu.upper())
    return _MACHINES[machine] if machine is not None else None


def tool_name(tool: str, binary: Path | None = None) -> str:
    """SDK name of a tool for the binary's architecture, e.g. ntox86_64-gdb."""
    return f"{_MACHINES[_machine(binary)][0]}-{tool}"


def find_tool(name: str, explicit: str | None = None, *, option: str | None = None) -> str:
    """Path of an SDK tool: `explicit` if given, else on PATH, else in $QNX_HOST/usr/bin."""
    if explicit:
        found = shutil.which(explicit)
        if found is None:
            raise QtkError(f"{name.split('-')[-1]} not found: {explicit}")
        return found
    found = shutil.which(name)
    if found:
        return found
    qnx_host = os.environ.get("QNX_HOST")
    if qnx_host:
        candidate = Path(qnx_host) / "usr" / "bin" / name
        if candidate.is_file():
            return str(candidate)
    hint = f" or pass {option}" if option else ""
    raise QtkError(f"cannot find {name}; source the SDK's qnxsdp-env.sh{hint}")


def target_lib_dirs(binary: Path | None = None) -> list[Path]:
    """The SDK's library folders for the binary's architecture (empty without $QNX_TARGET)."""
    qnx_target = os.environ.get("QNX_TARGET")
    if not qnx_target:
        return []
    arch_dir = Path(qnx_target) / _MACHINES[_machine(binary)][1]
    return [arch_dir / "lib", arch_dir / "usr" / "lib"]


def target_lib(soname: str, binary: Path | None = None) -> Path:
    """A target library from the SDK, e.g. libasan.so.8, resolved to the real file."""
    for folder in target_lib_dirs(binary):
        candidate = folder / soname
        if candidate.exists():
            return candidate.resolve()
    raise QtkError(f"cannot find {soname} in the SDK; source the SDK's qnxsdp-env.sh")


def addr2line(
    elf: Path,
    offsets: list[int],
    *,
    binary: Path | None = None,
    explicit: str | None = None,
    runner: Runner = run_tool,
) -> dict[int, tuple[str, str]]:
    """offset -> (function, "file:line" or "") for offsets into `elf`, via the SDK's addr2line.

    `binary` picks the architecture (default: elf itself). Unknown offsets are left out.
    Raises QtkError when the tool is missing or fails.
    """
    tool = find_tool(tool_name("addr2line", binary or elf), explicit, option="--addr2line")
    unique = sorted(set(offsets))
    proc = runner([tool, "-f", "-C", "-e", str(elf), *(hex(o) for o in unique)])
    out = proc.stdout.splitlines()
    if proc.returncode != 0 or len(out) != 2 * len(unique):
        raise QtkError(f"addr2line failed for {elf.name}")
    names: dict[int, tuple[str, str]] = {}
    for i, offset in enumerate(unique):
        function, location = out[2 * i], out[2 * i + 1]
        if function != "??":
            names[offset] = (function, "" if location.startswith("??") else location)
    return names
