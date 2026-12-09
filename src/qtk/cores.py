"""Core dumps on a QNX target: where dumper writes them, finding a program's fresh core, and
turning a core into a backtrace with the SDK's gdb."""

from __future__ import annotations

import posixpath
import re
import time
from pathlib import Path

from qtk import sdk
from qtk.errors import QtkError
from qtk.transport import Transport, quote

# Core file names come from the target. Only plain names are copied: they become a path on the
# host and an entry in a zip, so "..", "\\", ":" or a leading "-" must never get through.
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.+ -]*$")

# `ls -lnt` line: perms, links, uid, gid, size, date, name. QNX 8.0 prints ISO dates
# ("2026-12-09 10:50"); other ls builds print "Dec 09 10:50".
# Real output: tests/fixtures/ls_dumper.txt
_LS_RE = re.compile(
    r"^-\S*\s+\d+\s+\S+\s+\S+\s+(?P<size>\d+)\s+"
    r"(?:\d{4}-\d\d-\d\d\s+\S+|\S+\s+\d+\s+\S+)\s+(?P<name>.+)$"
)

# A frame line in gdb's `bt` output: "#0  0x... in parse_header (packet=0x0) at crashy.c:8".
_FRAME_RE = re.compile(r"^#\d+\s")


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


def dump_dir(transport: Transport) -> str | None:
    """dumper's core directory on the target, or None if dumper isn't running with -d."""
    return find_dump_dir(transport.run("pidin arg").stdout)


def fresh_core(
    transport: Transport,
    directory: str,
    program: str,
    stamp: str,
    *,
    attempts: int = 10,
    interval: float = 0.5,
) -> str | None:
    """Remote path of `program`'s core if dumper wrote it since `stamp` was created.

    dumper names cores <program>.core and writes them after the process has died, so we wait
    until the file is newer than the stamp and its size has stopped changing.
    """
    name = f"{posixpath.basename(program)}.core"
    if not SAFE_NAME_RE.match(name):
        return None
    core = posixpath.join(directory, name)
    # "Not older than the stamp" rather than `-nt`: QNX compares whole seconds, and a core
    # written in the same second as the stamp is not "newer" than it.
    check = (
        f"[ -f {quote(core)} ] && ! [ {quote(stamp)} -nt {quote(core)} ] && ls -ln {quote(core)}"
    )
    last_size = -1
    for attempt in range(attempts):
        listed = parse_ls(transport.run(check).stdout)
        size = listed[0][1] if listed else -1
        if size > 0 and size == last_size:
            return core
        last_size = size
        if attempt + 1 < attempts:
            time.sleep(interval)
    return core if last_size > 0 else None


def backtrace(
    core: Path, binary: Path, *, gdb: str | None = None, runner: sdk.Runner = sdk.run_tool
) -> str:
    """The crash's signal line and stack, from the SDK's gdb run on the host.

    gdb runs with -nx and auto-load off, so nothing in the user's home or build tree (a
    .gdbinit, Python scripts next to the binary) is executed while reading untrusted cores.
    """
    tool = sdk.find_tool(sdk.tool_name("gdb", binary), gdb, option="--gdb")
    libs = ":".join(str(p) for p in sdk.target_lib_dirs(binary))
    args = [tool, "-nx", "-batch", "-iex", "set auto-load off"]
    if libs:
        args += ["-ex", f"set solib-search-path {libs}"]
    args += ["-ex", "bt", str(binary), str(core)]
    proc = runner(args)
    text = parse_backtrace(proc.stdout)
    if not text:
        detail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["no output"]
        raise QtkError(f"gdb could not read {core.name}: {detail[0]}")
    return text


def parse_backtrace(gdb_output: str) -> str:
    """Keep gdb's "Program terminated with signal ..." line and the last full stack.

    gdb prints the crashing frame once when it loads the core and again as #0 of `bt`;
    the stack starts at the last "#0". Real output: tests/fixtures/gdb_bt_crashy.txt.
    """
    lines = gdb_output.splitlines()
    signal = next((line for line in lines if line.startswith("Program terminated")), "")
    starts = [i for i, line in enumerate(lines) if line.startswith("#0 ")]
    if not starts:
        return ""
    frames = [line for line in lines[starts[-1] :] if _FRAME_RE.match(line)]
    return "\n".join([signal, *frames] if signal else frames)
