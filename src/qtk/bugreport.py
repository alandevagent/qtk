"""Collect a QNX target's state into one zip file for a bug report."""

from __future__ import annotations

import json
import posixpath
import re
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qtk import __version__
from qtk.errors import QtkError
from qtk.parsers import PIDIN_FORMAT, SLOG2INFO_ARGS, group_processes, parse_pidin, parse_slog2
from qtk.transport import Transport, quote

# (file in the zip, command on the target). Failures are recorded, never fatal.
COMMANDS: tuple[tuple[str, str], ...] = (
    ("system/uname.txt", "uname -a"),
    ("system/pidin_info.txt", "pidin info"),
    ("system/df.txt", "df -h"),
    ("system/ifconfig.txt", "ifconfig"),
    ("processes/pidin.txt", "pidin"),
    ("processes/pidin_qtk.txt", f"pidin -F {quote(PIDIN_FORMAT)}"),
    ("processes/pidin_args.txt", "pidin arg"),
    ("processes/pidin_mem.txt", "pidin mem"),
    ("logs/slog2info.txt", quote("slog2info", *SLOG2INFO_ARGS)),
)

MAX_CORE_BYTES = 64 * 1024 * 1024
# Core file names come from the target. Only plain names are copied: they become a path on the
# host and an entry in the zip, so "..", "\\", ":" or a leading "-" must never get through.
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.+ -]*$")

Progress = Callable[[str], None]


@dataclass
class BugReport:
    path: Path
    commands: list[dict[str, Any]] = field(default_factory=list)
    cores: list[str] = field(default_factory=list)
    skipped_cores: list[str] = field(default_factory=list)
    dump_dir: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "commands": self.commands,
            "dump_dir": self.dump_dir,
            "cores": self.cores,
            "skipped_cores": self.skipped_cores,
        }


def find_dump_dir(pidin_args: str) -> str | None:
    """Where `dumper` writes core files, read from its own command line (`-d <dir>`).

    `pidin arg` lines are "<pid> <argv0> <args...>". Only a process whose argv[0] is dumper
    counts. Without `-d` we return None rather than guess dumper's built-in default.
    """
    for line in pidin_args.splitlines():
        words = line.split()
        if len(words) < 2 or not words[0].isdigit() or posixpath.basename(words[1]) != "dumper":
            continue
        args = words[2:]
        for i, word in enumerate(args):
            if word == "-d" and i + 1 < len(args):
                return args[i + 1]
            if word.startswith("-d") and len(word) > 2:
                return word[2:]
    return None


# `ls -lnt` line: perms, links, uid, gid, size, date, name. QNX 8.0 prints ISO dates
# ("2026-12-09 10:50"); other ls builds print "Dec 09 10:50".
# Real output: tests/fixtures/ls_dumper.txt
_LS_RE = re.compile(
    r"^-\S*\s+\d+\s+\S+\s+\S+\s+(?P<size>\d+)\s+"
    r"(?:\d{4}-\d\d-\d\d\s+\S+|\S+\s+\d+\s+\S+)\s+(?P<name>.+)$"
)


def parse_ls(text: str) -> list[tuple[str, int]]:
    """(name, size) of the regular files in `ls -lnt` output, in listed order."""
    files: list[tuple[str, int]] = []
    for line in text.splitlines():
        match = _LS_RE.match(line.rstrip())
        if match:
            files.append((match["name"], int(match["size"])))
    return files


def list_cores(transport: Transport, dump_dir: str) -> list[tuple[str, int]]:
    """(name, size) of regular files in the dump directory, newest first."""
    result = transport.run(f"ls -lnt {quote(dump_dir)}")
    return parse_ls(result.stdout) if result.returncode == 0 else []


def collect(
    transport: Transport,
    out: Path,
    *,
    include_cores: bool = True,
    max_core_bytes: int = MAX_CORE_BYTES,
    progress: Progress = lambda _msg: None,
) -> BugReport:
    report = BugReport(path=out)
    outputs: dict[str, str] = {}
    errors: list[str] = []
    for name, command in COMMANDS:
        progress(f"collecting {name} ...")
        try:
            result = transport.run(command, timeout=60)
        except QtkError as exc:  # e.g. a timeout: record it and keep collecting
            errors.append(str(exc))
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
    if len(errors) == len(COMMANDS):
        raise QtkError(errors[0])  # nothing collected at all, e.g. target unreachable

    report.dump_dir = find_dump_dir(outputs.get("processes/pidin_args.txt", ""))

    with tempfile.TemporaryDirectory(prefix="qtk-bugreport-") as tmp:
        core_dir = Path(tmp)
        if include_cores and report.dump_dir:
            for name, size in list_cores(transport, report.dump_dir):
                if not _SAFE_NAME_RE.match(name):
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
            threads = parse_pidin(outputs.get("processes/pidin_qtk.txt", ""))
            zf.writestr(
                "processes/processes.json",
                json.dumps([p.to_dict() for p in group_processes(threads)], indent=2),
            )
            entries = parse_slog2(outputs.get("logs/slog2info.txt", ""))
            zf.writestr("logs/slog2info.json", json.dumps([e.to_dict() for e in entries], indent=2))
            for name in report.cores:
                path = core_dir / name
                if path.exists():
                    zf.write(path, f"cores/{name}")
            manifest = {
                "tool": f"qtk {__version__}",
                "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "target": {"name": transport.target.name, "host": transport.target.host},
                **report.to_dict(),
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
    return report
