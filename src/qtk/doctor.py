"""`qtk doctor`: check everything qtk's commands rely on, on the host and on the target, and say
how to fix what is missing.

Each check names the commands that need it, so a warning about, say, librcheck only matters to
someone who wants `qtk memcheck`.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from qtk import cores, sdk
from qtk.errors import QtkError
from qtk.parsers import parse_df_available_kb, parse_pidin_info
from qtk.transport import Transport

Status = Literal["ok", "warn", "fail"]

ASAN_FREE_MB = 3072  # ASan on QNX refuses to start with less ("needs at least 3G of RAM")
MIN_TMP_KB = 100 * 1024
# The target's default library path (getconf _CS_LIBPATH), searched for librcheck.so.
_FIND_RCHECK = (
    "for d in $(getconf _CS_LIBPATH | tr : ' '); do "
    '[ -e "$d/librcheck.so" ] && echo "$d/librcheck.so"; done; true'
)


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    detail: str
    fix: str = ""
    needed_by: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run(transport: Transport) -> list[Check]:
    """Every check, in the order a user would fix them. Target checks stop if SSH fails."""
    checks: list[Check] = []
    target = transport.target
    try:
        info_text = transport.run("pidin info").stdout
    except QtkError as exc:
        checks.append(
            Check(
                "ssh",
                "fail",
                str(exc),
                f"start the target, then check `ssh -p {target.port} {target.user}@{target.host}`"
                " works without a password",
                "every target command",
            )
        )
        return checks + host_checks(None)
    checks.append(Check("ssh", "ok", f"{target.user}@{target.host}:{target.port} answers"))
    info = parse_pidin_info(info_text)
    if info is None:
        checks.append(
            Check("qnx", "fail", "`pidin info` gave no CPU/Release line; is this QNX?", "", "all")
        )
        return checks + host_checks(None)
    release_ok = info.release.startswith("8.")
    checks.append(
        Check(
            "qnx",
            "ok" if release_ok else "warn",
            f"QNX {info.release} on {info.cpu}",
            "" if release_ok else "qtk is tested on QNX 8.0 only",
        )
    )
    enough = info.free_mb >= ASAN_FREE_MB
    checks.append(
        Check(
            "memory",
            "ok" if enough else "warn",
            f"{info.free_mb} MB free of {info.total_mb} MB",
            "" if enough else f"give the target {ASAN_FREE_MB // 1024} GB or more free",
            "qtk sanitize, qtk fuzz with ASan",
        )
    )
    checks.append(_tmp_space(transport))
    checks.append(_dumper(transport))
    checks.append(_librcheck(transport))
    return checks + host_checks(info.cpu)


def _tmp_space(transport: Transport) -> Check:
    free = parse_df_available_kb(transport.run("df -k /tmp").stdout)
    if free is None:
        return Check("disk", "warn", "could not read `df -k /tmp`", needed_by="all")
    ok = free >= MIN_TMP_KB
    return Check(
        "disk",
        "ok" if ok else "warn",
        f"{free // 1024} MB free in /tmp",
        "" if ok else "free space in /tmp: qtk copies programs and collects results there",
        "every command that runs a program",
    )


def _dumper(transport: Transport) -> Check:
    directory = cores.dump_dir(transport)
    if directory:
        return Check("dumper", "ok", f"core files go to {directory}")
    return Check(
        "dumper",
        "warn",
        "dumper is not running with -d <dir>",
        "start `dumper -d /data/var/dumper` on the target",
        "backtraces in qtk test",
    )


def _librcheck(transport: Transport) -> Check:
    found = transport.run(_FIND_RCHECK).stdout.split()
    if found:
        return Check("librcheck", "ok", found[0])
    return Check(
        "librcheck",
        "warn",
        "librcheck.so is not on the target's library path",
        "add librcheck.so (from the SDK) to the target image",
        "qtk memcheck",
    )


def host_checks(cpu: str | None) -> list[Check]:
    checks: list[Check] = []
    for tool, needed_by in (("ssh", "every target command"), ("scp", "push, pull, run")):
        if shutil.which(tool) is None:
            checks.append(
                Check(tool, "fail", f"{tool} is not on PATH", "install OpenSSH", needed_by)
            )
    arch = sdk.for_cpu(cpu) if cpu else sdk.for_cpu("X86_64")
    if arch is None:
        checks.append(Check("sdk", "warn", f"qtk knows no SDK tools for CPU {cpu}"))
        return checks
    prefix, arch_dir = arch
    if not os.environ.get("QNX_HOST") or not os.environ.get("QNX_TARGET"):
        checks.append(
            Check(
                "sdk",
                "warn",
                "$QNX_HOST and $QNX_TARGET are not set",
                "source the SDK's qnxsdp-env.sh",
                "cov report, backtraces, sanitize, fuzz",
            )
        )
    for tool, needed_by in (
        ("gcov", "qtk cov report"),
        ("gdb", "backtraces in qtk test and qtk backtrace"),
        ("addr2line", "qtk memcheck, qtk sanitize, qtk fuzz"),
    ):
        name = f"{prefix}-{tool}"
        try:
            checks.append(Check(tool, "ok", sdk.find_tool(name)))
        except QtkError:
            checks.append(
                Check(
                    tool, "warn", f"{name} not found", "source the SDK's qnxsdp-env.sh", needed_by
                )
            )
    qnx_target = os.environ.get("QNX_TARGET")
    asan = Path(qnx_target) / arch_dir / "lib" / "libasan.so.8" if qnx_target else None
    if asan is not None and asan.exists():
        checks.append(Check("libasan", "ok", str(asan)))
    else:
        checks.append(
            Check(
                "libasan",
                "warn",
                "libasan.so.8 not found in the SDK",
                "source the SDK's qnxsdp-env.sh",
                "qtk sanitize, qtk fuzz with ASan",
            )
        )
    afl = os.environ.get("QTK_AFL_FUZZ")
    if afl and Path(afl).is_file():
        checks.append(Check("afl-fuzz", "ok", afl))
    else:
        checks.append(
            Check(
                "afl-fuzz",
                "warn",
                f"$QTK_AFL_FUZZ {'is not a file: ' + afl if afl else 'is not set'}",
                "build afl-fuzz for QNX and point $QTK_AFL_FUZZ at it (or pass --afl-fuzz)",
                "qtk fuzz",
            )
        )
    return checks
