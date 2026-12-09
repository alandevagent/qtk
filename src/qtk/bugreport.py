"""Collect a QNX target's state into one zip file for a bug report."""

from __future__ import annotations

import json
import posixpath
import tempfile
import time
import zipfile
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qtk import __version__, cores
from qtk.cores import SAFE_NAME_RE, find_dump_dir, list_cores
from qtk.device import PIDIN_COMMAND, slog2info_command
from qtk.errors import QtkError
from qtk.parsers import group_processes, parse_pidin, parse_slog2
from qtk.transport import RunResult, Transport

# (file in the zip, command on the target). Failures are recorded, never fatal.
COMMANDS: tuple[tuple[str, str], ...] = (
    ("system/uname.txt", "uname -a"),
    ("system/pidin_info.txt", "pidin info"),
    ("system/df.txt", "df -h"),
    ("system/ifconfig.txt", "ifconfig"),
    ("processes/pidin.txt", "pidin"),
    ("processes/pidin_qtk.txt", PIDIN_COMMAND),
    ("processes/pidin_args.txt", "pidin arg"),
    ("processes/pidin_mem.txt", "pidin mem"),
    ("logs/slog2info.txt", slog2info_command()),
)

MAX_CORE_BYTES = 64 * 1024 * 1024
Progress = Callable[[str], None]
Backtracer = Callable[[Path, Path], str]


@dataclass
class BugReport:
    path: Path
    commands: list[dict[str, Any]] = field(default_factory=list)
    cores: list[str] = field(default_factory=list)
    skipped_cores: list[str] = field(default_factory=list)
    backtraces: list[str] = field(default_factory=list)  # cores with a .backtrace.txt
    backtrace_errors: list[str] = field(default_factory=list)
    dump_dir: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "commands": self.commands,
            "dump_dir": self.dump_dir,
            "cores": self.cores,
            "skipped_cores": self.skipped_cores,
            "backtraces": self.backtraces,
            "backtrace_errors": self.backtrace_errors,
        }


def _backtrace(
    report: BugReport,
    core: Path,
    binaries: Mapping[str, Path],
    backtracer: Backtracer,
    progress: Progress,
) -> str:
    program = core.name.removesuffix(".core")
    binary = binaries.get(program)
    if binary is None:
        return ""
    progress(f"backtrace for {core.name} ...")
    try:
        text = backtracer(core, binary)
    except QtkError as exc:
        report.backtrace_errors.append(f"{core.name}: {exc}")
        return ""
    report.backtraces.append(core.name)
    return text


def _try_run(transport: Transport, command: str) -> RunResult | QtkError:
    try:
        return transport.run(command, timeout=60)
    except QtkError as exc:
        return exc


def collect(
    transport: Transport,
    out: Path,
    *,
    include_cores: bool = True,
    max_core_bytes: int = MAX_CORE_BYTES,
    progress: Progress = lambda _msg: None,
    binaries: Mapping[str, Path] | None = None,
    backtracer: Backtracer = cores.backtrace,
) -> BugReport:
    """Collect the target's state into `out`.

    `binaries` maps program names to local unstripped binaries: a core named <program>.core
    then gets a gdb backtrace next to it in the zip. A failed backtrace is noted, never fatal.
    """
    report = BugReport(path=out)
    outputs: dict[str, str] = {}
    # Each command is its own ssh connection: run a few at once, report them in order.
    # Four stays well under sshd's default MaxStartups (10 unauthenticated connections).
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = [
            (name, command, pool.submit(_try_run, transport, command)) for name, command in COMMANDS
        ]
        results = []
        for name, command, future in pending:
            progress(f"collecting {name} ...")
            results.append((name, command, future.result()))
    for name, command, result in results:
        if isinstance(result, QtkError):  # e.g. a timeout: record it and keep collecting
            exc = result
            outputs[name] = ""
            report.commands.append(
                {"file": name, "command": command, "exit_code": None, "error": str(exc)}
            )
            continue
        outputs[name] = result.stdout
        report.commands.append(
            {"file": name, "command": command, "exit_code": result.returncode}
            | ({"stderr": result.stderr.strip()} if result.stderr.strip() else {})
        )
    if all(c["exit_code"] is None for c in report.commands):
        raise QtkError(report.commands[0]["error"])  # nothing collected, e.g. target unreachable

    report.dump_dir = find_dump_dir(outputs["processes/pidin_args.txt"])

    with tempfile.TemporaryDirectory(prefix="qtk-bugreport-") as tmp:
        core_dir = Path(tmp)
        if include_cores and report.dump_dir:
            for name, size in list_cores(transport, report.dump_dir):
                if not SAFE_NAME_RE.match(name):
                    report.skipped_cores.append(f"{name!r} (unusual file name, not copied)")
                    continue
                if size > max_core_bytes:
                    report.skipped_cores.append(f"{name} ({size} bytes, over limit)")
                    continue
                progress(f"copying core {name} ...")
                try:
                    transport.pull(posixpath.join(report.dump_dir, name), core_dir / name)
                except QtkError as exc:
                    report.skipped_cores.append(f"{name} (copy failed: {exc})")
                    continue
                report.cores.append(name)

        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, text in outputs.items():
                zf.writestr(name, text)
            threads = parse_pidin(outputs["processes/pidin_qtk.txt"])
            zf.writestr(
                "processes/processes.json",
                json.dumps([p.to_dict() for p in group_processes(threads)], indent=2),
            )
            entries = parse_slog2(outputs["logs/slog2info.txt"])
            zf.writestr("logs/slog2info.json", json.dumps([e.to_dict() for e in entries], indent=2))
            for name in report.cores:
                path = core_dir / name
                if path.exists():
                    zf.write(path, f"cores/{name}")
                    text = _backtrace(report, path, binaries or {}, backtracer, progress)
                    if text:
                        zf.writestr(f"cores/{name}.backtrace.txt", text + "\n")
            manifest = {
                "tool": f"qtk {__version__}",
                "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "target": {"name": transport.target.name, "host": transport.target.host},
                **report.to_dict(),
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
    return report
