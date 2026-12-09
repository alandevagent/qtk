"""On-target code coverage: run an instrumented binary on QNX, bring the .gcda files home,
and turn them into reports with gcovr and the QNX SDK's gcov.

How it works (verified on QNX 8.0, see the qnx-target skill):
- qcc builds with `-fprofile-arcs -ftest-coverage` (link with `-fprofile-arcs`); each object gets
  a .gcno next to it, and the binary embeds the absolute host path of each .gcda to write.
- Those host paths don't exist on the target, so we set GCOV_PREFIX/GCOV_PREFIX_STRIP: the
  target writes `<prefix>/<path relative to the build dir>` instead.
- Existing local .gcda files are pushed first, so the target's gcov runtime adds to them;
  several test programs (or runs) therefore accumulate into one report.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from qtk import device
from qtk.errors import QtkError
from qtk.transport import RunResult, Transport, quote

DEFAULT_GCOV = "ntox86_64-gcov"  # SDK gcov for x86_64 targets (QNX SDP 8.0, GCC 12.2)

# A whole C string (not preceded by printable bytes) that is an absolute path ending in .gcda,
# as stored in an instrumented binary.
_GCDA_RE = re.compile(rb"(?<![\x20-\x7e])((?:/|[A-Za-z]:[/\\])[\x20-\x7e]{1,4000}?\.gcda)\x00")


@dataclass(frozen=True)
class GcdaMapping:
    """Where the binary's coverage files go on the target and where they belong locally."""

    strip: int  # GCOV_PREFIX_STRIP: leading path components the target drops
    files: tuple[str, ...]  # .gcda paths relative to the build dir (posix)
    unmatched: tuple[str, ...] = ()  # embedded paths with no .gcno under the build dir


@dataclass
class CovRunResult:
    returncode: int
    updated: list[str] = field(default_factory=list)  # .gcda files written in the build dir
    missing: list[str] = field(default_factory=list)  # expected but not produced
    unmatched: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)  # old-build .gcda dropped, not merged
    stdout: str = ""
    stderr: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.returncode,
            "updated": self.updated,
            "missing": self.missing,
            "unmatched": self.unmatched,
            "stale": self.stale,
        }


def embedded_gcda_paths(binary: Path) -> list[str]:
    """The .gcda paths an instrumented binary will write, in posix form."""
    found = {
        m.group(1).decode("ascii").replace("\\", "/")
        for m in _GCDA_RE.finditer(binary.read_bytes())
    }
    return sorted(found)


def _components(path: str) -> list[str]:
    return [part for part in path.split("/") if part]


def map_gcda(embedded: Sequence[str], build_dir: Path) -> GcdaMapping:
    """Match embedded .gcda paths to .gcno files under build_dir and work out the strip count.

    Matching by path suffix (not by comparing absolute paths) lets the binary be built under a
    different mount of the same tree, e.g. /mnt/d/... in WSL vs D:\\... on Windows.
    """
    local = {
        gcno.relative_to(build_dir).with_suffix(".gcda").as_posix()
        for gcno in build_dir.rglob("*.gcno")
    }
    if not local:
        raise QtkError(
            f"no .gcno files under {build_dir}; build with -fprofile-arcs -ftest-coverage"
        )
    strip: int | None = None
    files: list[str] = []
    unmatched: list[str] = []
    for path in embedded:
        parts = _components(path)
        # Longest relative suffix that is a known object: the build dir is everything before it.
        rel = next(
            ("/".join(parts[i:]) for i in range(len(parts)) if "/".join(parts[i:]) in local),
            None,
        )
        if rel is None:
            unmatched.append(path)
            continue
        this_strip = len(parts) - len(_components(rel))
        if strip is not None and this_strip != strip:
            raise QtkError(
                f"objects were built under different roots ({path}); "
                "point --build-dir at their common parent"
            )
        strip = this_strip
        files.append(rel)
    if strip is None:
        hint = embedded[0] if embedded else "(none)"
        raise QtkError(
            f"none of the binary's coverage files are under {build_dir} (it writes e.g. {hint})"
        )
    return GcdaMapping(strip=strip, files=tuple(sorted(files)), unmatched=tuple(unmatched))


def reset(build_dir: Path) -> list[Path]:
    """Delete accumulated .gcda files under build_dir."""
    removed = sorted(build_dir.rglob("*.gcda"))
    for path in removed:
        path.unlink()
    return removed


def run(
    transport: Transport,
    binary: Path,
    build_dir: Path,
    options: device.RunOptions,
    *,
    stream: bool = True,
    reset_first: bool = False,
) -> CovRunResult:
    """Run an instrumented binary on the target and merge its coverage into build_dir.

    With reset_first, earlier .gcda files are deleted, but only once the inputs are known
    to be valid, so a typo doesn't throw away collected coverage.
    """
    if not binary.is_file():
        raise QtkError(f"no such file: {binary}")
    if not build_dir.is_dir():
        raise QtkError(f"no such directory: {build_dir}")
    embedded = embedded_gcda_paths(binary)
    if not embedded:
        raise QtkError(
            f"{binary} has no coverage instrumentation; "
            "compile with -fprofile-arcs -ftest-coverage and link with -fprofile-arcs"
        )
    foreign = [p for p in embedded if not p.startswith("/")]
    if foreign:
        # The target's gcov runtime only applies GCOV_PREFIX to absolute POSIX paths.
        raise QtkError(
            f"{binary} writes coverage to non-POSIX paths (e.g. {foreign[0]}); "
            "build it on a Linux or WSL host"
        )
    mapping = map_gcda(embedded, build_dir)
    if reset_first:
        reset(build_dir)
    remote_dir = posixpath.join(options.remote_dir, f"cov-{uuid.uuid4().hex[:12]}")

    with tempfile.TemporaryDirectory(prefix="qtk-cov-") as tmp:
        stale = _seed_target(transport, build_dir, mapping, remote_dir, Path(tmp) / "seed")
        env = {
            **dict(options.env or {}),
            "GCOV_PREFIX": remote_dir,
            "GCOV_PREFIX_STRIP": str(mapping.strip),
        }
        try:
            result: RunResult = device.run(
                transport, binary, replace(options, env=env), stream=stream
            )
            pulled = Path(tmp) / "pulled"
            transport.pull(remote_dir, pulled)  # remote_dir always exists (see _seed_target)
        finally:
            if not options.keep:
                transport.run(f"rm -rf {quote(remote_dir)}")
        updated, missing = [], []
        for rel in mapping.files:
            source = pulled.joinpath(*PurePosixPath(rel).parts)
            if source.is_file():
                dest = build_dir.joinpath(*PurePosixPath(rel).parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
                updated.append(rel)
            else:
                missing.append(rel)
    return CovRunResult(
        returncode=result.returncode,
        updated=updated,
        missing=missing,
        unmatched=list(mapping.unmatched),
        stale=stale,
        stdout=result.stdout,
        stderr=result.stderr,
    )


def _seed_target(
    transport: Transport, build_dir: Path, mapping: GcdaMapping, remote_dir: str, stage: Path
) -> list[str]:
    """Create remote_dir on the target, holding the .gcda files we already have locally.

    A .gcda older than its .gcno is from a previous build: it is deleted, not merged, and
    returned so the caller can say so.
    """
    stage.mkdir()
    seeded = 0
    stale: list[str] = []
    for rel in mapping.files:
        existing = build_dir.joinpath(*PurePosixPath(rel).parts)
        if existing.is_file():
            gcno = existing.with_suffix(".gcno")
            if gcno.is_file() and existing.stat().st_mtime < gcno.stat().st_mtime:
                existing.unlink()
                stale.append(rel)
                continue
            target = stage.joinpath(*PurePosixPath(rel).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(existing, target)
            seeded += 1
    parent = posixpath.dirname(remote_dir)
    prepare = transport.run(f"mkdir -p {quote(parent)} && rm -rf {quote(remote_dir)}")
    if prepare.returncode != 0:
        raise QtkError(f"cannot prepare {parent} on target: {prepare.stderr.strip()}")
    if seeded:
        # remote_dir does not exist yet, so scp -r creates it with the stage's contents.
        transport.push(stage, remote_dir)
    else:
        made = transport.run(f"mkdir -p {quote(remote_dir)}")
        if made.returncode != 0:
            raise QtkError(f"cannot create {remote_dir} on target: {made.stderr.strip()}")
    return stale


# -- report -------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReportOptions:
    build_dir: Path
    root: Path
    html: Path | None = None  # directory for the HTML report
    cobertura: Path | None = None  # XML for CI systems
    fail_under: float | None = None  # minimum line coverage, percent
    gcov: str | None = None
    exclude: Sequence[str] = ()  # gcovr --exclude regexes


@dataclass(frozen=True)
class Summary:
    line_percent: float
    lines_covered: int
    lines_total: int
    branch_percent: float | None
    function_percent: float | None
    text: str  # gcovr's table

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_percent": self.line_percent,
            "lines_covered": self.lines_covered,
            "lines_total": self.lines_total,
            "branch_percent": self.branch_percent,
            "function_percent": self.function_percent,
        }


Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _run_gcovr(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, check=False)


def find_gcov(explicit: str | None) -> str:
    """The SDK gcov: --gcov, else on PATH, else in $QNX_HOST (set by qnxsdp-env.sh)."""
    if explicit:
        found = shutil.which(explicit)
        if found is None:
            raise QtkError(f"gcov not found: {explicit}")
        return found
    found = shutil.which(DEFAULT_GCOV)
    if found:
        return found
    qnx_host = os.environ.get("QNX_HOST")
    if qnx_host:
        candidate = Path(qnx_host) / "usr" / "bin" / DEFAULT_GCOV
        if candidate.is_file():
            return str(candidate)
    raise QtkError(f"cannot find {DEFAULT_GCOV}; source the SDK's qnxsdp-env.sh or pass --gcov")


def gcovr_args(options: ReportOptions, gcov: str, summary_json: Path) -> list[str]:
    args = [sys.executable, "-m", "gcovr", "--root", str(options.root)]
    args += ["--gcov-executable", gcov, "--json-summary", str(summary_json), "--txt", "-"]
    for pattern in options.exclude:
        args += ["--exclude", pattern]
    if options.html is not None:
        args += ["--html-details", str(options.html / "index.html")]
    if options.cobertura is not None:
        args += ["--cobertura", str(options.cobertura)]
    args.append(str(options.build_dir))
    return args


def report(options: ReportOptions, *, runner: Runner = _run_gcovr) -> Summary:
    if not options.build_dir.is_dir():
        raise QtkError(f"no such directory: {options.build_dir}")
    if not any(options.build_dir.rglob("*.gcda")):
        raise QtkError(f"no .gcda files under {options.build_dir}; run `qtk cov run` first")
    gcov = find_gcov(options.gcov)
    if options.html is not None:
        options.html.mkdir(parents=True, exist_ok=True)
    if options.cobertura is not None:
        options.cobertura.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="qtk-gcovr-") as tmp:
        summary_json = Path(tmp) / "summary.json"
        proc = runner(gcovr_args(options, gcov, summary_json))
        if proc.returncode != 0 or not summary_json.is_file():
            detail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["no output"]
            raise QtkError(f"gcovr failed: {detail[0]}")
        data = json.loads(summary_json.read_text(encoding="utf-8"))
    return Summary(
        line_percent=float(data.get("line_percent", 0.0)),
        lines_covered=int(data.get("line_covered", 0)),
        lines_total=int(data.get("line_total", 0)),
        branch_percent=_optional_float(data.get("branch_percent")),
        function_percent=_optional_float(data.get("function_percent")),
        text=proc.stdout,
    )


def _optional_float(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None
