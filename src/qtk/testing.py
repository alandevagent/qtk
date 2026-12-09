"""`qtk test`: run test binaries on a QNX target and report the results as JUnit XML.

Each binary runs in its own staging folder with an on-target timeout. Test frameworks write
their own JUnit report there (GoogleTest, Catch2, CppUTest), which is pulled back and parsed;
a plain program counts as one test that passes when it exits 0. When a binary is killed by a
signal, its fresh core dump is pulled and turned into a gdb backtrace on the host, attached to
the failure. One bad binary (crash, hang) never stops the others.
"""

from __future__ import annotations

import posixpath
import re
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from qtk import cores, device, junit
from qtk.errors import QtkError
from qtk.transport import Transport, quote

Framework = Literal["plain", "gtest", "catch2", "cpputest"]
FRAMEWORKS: tuple[str, ...] = ("auto", "plain", "gtest", "catch2", "cpputest")
REPORT = "results.xml"
MAX_REPORT_BYTES = junit.MAX_XML_BYTES
_CPPUTEST_REPORT_RE = re.compile(r"^cpputest_[A-Za-z0-9_.-]+\.xml$")
# Exit codes 128+N from the target's shell: the program died from signal N.
_SIGNALS = {4: "SIGILL", 6: "SIGABRT", 8: "SIGFPE", 9: "SIGKILL", 10: "SIGBUS", 11: "SIGSEGV"}

Backtracer = Callable[[Path, Path], str]
Progress = Callable[[str], None]


@dataclass(frozen=True)
class TestOptions:
    framework: str = "auto"
    args: Sequence[str] = ()
    env: Mapping[str, str] | None = None
    timeout: float = 300.0  # per binary, enforced on the target
    backtrace: bool = True


@dataclass
class BinaryResult:
    binary: str
    framework: Framework
    returncode: int
    seconds: float
    cases: list[junit.Case] = field(default_factory=list)
    timed_out: bool = False
    signal: str | None = None
    core: str | None = None
    backtrace: str = ""
    notes: list[str] = field(default_factory=list)
    stdout: str = ""
    stderr: str = ""

    @property
    def passed(self) -> bool:
        return all(c.status in ("passed", "skipped") for c in self.cases)

    def to_dict(self) -> dict[str, Any]:
        return {
            "binary": self.binary,
            "framework": self.framework,
            "exit_code": self.returncode,
            "seconds": round(self.seconds, 3),
            "passed": self.passed,
            "timed_out": self.timed_out,
            "signal": self.signal,
            "core": self.core,
            "backtrace": self.backtrace,
            "notes": self.notes,
            "summary": junit.summary(self.cases),
            "cases": [c.to_dict() for c in self.cases],
        }


def detect(binary: Path) -> Framework:
    """Which framework a test binary uses, from strings its code contains."""
    data = binary.read_bytes()
    if b"gtest_output" in data:  # GoogleTest's --gtest_output flag
        return "gtest"
    if b"CppUTest" in data and b"junit" in data:  # -o junit is parsed as "-o" + "junit"
        return "cpputest"
    if b"--reporter" in data and b"junit" in data:  # Catch2's -r/--reporter junit
        return "catch2"
    return "plain"


def framework_args(framework: Framework, report: str) -> list[str]:
    """Arguments that make the framework write a JUnit report (CppUTest: into the cwd)."""
    if framework == "gtest":
        return [f"--gtest_output=xml:{report}", "--gtest_color=no"]
    if framework == "catch2":
        return ["-r", "junit", "-o", report]
    if framework == "cpputest":
        return ["-ojunit"]
    return []


def run_tests(
    transport: Transport,
    binaries: Sequence[Path],
    options: TestOptions,
    *,
    backtracer: Backtracer = cores.backtrace,
    progress: Progress = lambda _m: None,
) -> list[BinaryResult]:
    for binary in binaries:
        if not binary.is_file():
            raise QtkError(f"no such file: {binary}")
    if options.framework not in FRAMEWORKS:
        raise QtkError(f"unknown framework {options.framework!r}")
    dump_dir = cores.dump_dir(transport) if options.backtrace else None
    results = []
    for binary in binaries:
        progress(f"running {binary.name} ...")
        results.append(_run_one(transport, binary, options, dump_dir, backtracer))
    return results


def _run_one(
    transport: Transport,
    binary: Path,
    options: TestOptions,
    dump_dir: str | None,
    backtracer: Backtracer,
) -> BinaryResult:
    framework: Framework = (
        detect(binary) if options.framework == "auto" else options.framework  # type: ignore[assignment]
    )
    with device.staging(transport) as remote_dir, tempfile.TemporaryDirectory() as tmp:
        report = posixpath.join(remote_dir, REPORT)
        run_options = device.RunOptions(
            args=[*framework_args(framework, report), *options.args],
            env=options.env,
            remote_dir=remote_dir,
            keep=True,
            target_timeout=options.timeout,
            timeout=options.timeout + 60,  # host-side backstop if the target stops answering
        )
        started = time.monotonic()
        try:
            run = device.run(transport, binary, run_options, stream=False)
        except QtkError as exc:  # e.g. the connection dropped mid-run
            return _failed_to_run(binary, framework, str(exc), time.monotonic() - started)
        result = BinaryResult(
            binary=binary.name,
            framework=framework,
            returncode=run.returncode,
            seconds=time.monotonic() - started,
            stdout=run.stdout,
            stderr=run.stderr,
        )
        # 124 (or 137 when -k had to kill it) only means "timed out" once the limit has passed;
        # before that it is the program's own exit code.
        result.timed_out = (
            run.returncode in (device.TIMED_OUT, device.KILLED_AFTER_TIMEOUT)
            and result.seconds >= options.timeout
        )
        if run.returncode > 128 and not result.timed_out:
            result.signal = _SIGNALS.get(run.returncode - 128, f"signal {run.returncode - 128}")
        if framework != "plain":
            result.cases = _pull_reports(
                transport, framework, remote_dir, Path(tmp), binary, result
            )
        if framework == "cpputest" and not result.signal and not result.timed_out:
            _check_cpputest_listing(transport, remote_dir, binary, options, result)
        if result.signal and not dump_dir and options.backtrace:
            result.notes.append("no backtrace: dumper is not running with a -d directory")
        if result.signal and dump_dir:
            _attach_backtrace(
                transport, binary, remote_dir, dump_dir, Path(tmp), result, backtracer
            )
    result.cases = _with_outcome(result, options.timeout)
    return result


def _pull_reports(
    transport: Transport,
    framework: Framework,
    remote_dir: str,
    local_dir: Path,
    binary: Path,
    result: BinaryResult,
) -> list[junit.Case]:
    if framework == "cpputest":
        listing = transport.run(f"ls {quote(remote_dir)}").stdout.split()
        names = [n for n in listing if _CPPUTEST_REPORT_RE.match(n)]
    else:
        names = [REPORT]
    cases: list[junit.Case] = []
    for name in names:
        local = local_dir / name
        try:
            transport.pull(posixpath.join(remote_dir, name), local)
        except QtkError:
            result.notes.append(f"no {framework} report ({name}) was written")
            continue
        if local.stat().st_size > MAX_REPORT_BYTES:
            result.notes.append(f"{name} is too large; ignored")
            continue
        try:
            text = local.read_text(encoding="utf-8", errors="replace")
            cases += junit.parse(text, default_suite=binary.name)
        except QtkError as exc:
            result.notes.append(f"{name}: {exc}")
    return cases


def _check_cpputest_listing(
    transport: Transport,
    remote_dir: str,
    binary: Path,
    options: TestOptions,
    result: BinaryResult,
) -> None:
    """Report tests that ran but are missing from CppUTest's JUnit files.

    CppUTest (4.0) writes one file per test group and reopens it for writing each time the
    group starts, so a group that runs in two parts keeps only its last part. `-ln` lists
    every selected test as GROUP.NAME; anything not in the JUnit cases is reported, and added
    as passed when the whole run passed.
    """
    listing = device.build_run_command(
        posixpath.join(remote_dir, binary.name),
        device.RunOptions(
            args=[*options.args, "-ln"], env=options.env, keep=True, target_timeout=60
        ),
    )
    run = transport.run(listing, timeout=120)
    if run.returncode != 0:
        result.notes.append("could not list the CppUTest tests (-ln) to check the JUnit files")
        return
    seen = {(c.suite, c.name) for c in result.cases}
    missing = [
        name for name in run.stdout.split() if "." in name and tuple(name.split(".", 1)) not in seen
    ]
    if not missing:
        return
    result.notes.append(
        f"{_count(len(missing), 'test')} ran but CppUTest's JUnit files do not list "
        "them (a test group that runs in two parts keeps only its last part)"
    )
    if result.returncode != 0:
        return  # their results are unknown; a failure with no failed case is reported anyway
    for name in missing:  # the whole run passed, so these did too (or were ignored)
        suite, case = name.split(".", 1)
        result.cases.append(junit.Case(suite, case, "passed", 0.0))


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _attach_backtrace(
    transport: Transport,
    binary: Path,
    remote_dir: str,
    dump_dir: str,
    local_dir: Path,
    result: BinaryResult,
    backtracer: Backtracer,
) -> None:
    stamp = posixpath.join(remote_dir, ".stamp")
    core = cores.fresh_core(transport, dump_dir, binary.name, stamp)
    if core is None:
        result.notes.append("no core dump found for this crash")
        return
    result.core = core
    local = local_dir / posixpath.basename(core)
    try:
        transport.pull(core, local)
        result.backtrace = backtracer(local, binary)
    except QtkError as exc:
        result.notes.append(f"no backtrace: {exc}")


def _with_outcome(result: BinaryResult, timeout: float) -> list[junit.Case]:
    """The framework's cases plus one for the process itself when it didn't end cleanly."""
    cases = list(result.cases)
    tail = _tail(result.stdout + result.stderr)
    if result.timed_out:
        message = f"timed out after {timeout:g}s"
        status: junit.Status = "error"
    elif result.signal:
        message = f"killed by {result.signal} (exit code {result.returncode})"
        status = "error"
    elif result.returncode != 0 and not any(c.status in ("failed", "error") for c in cases):
        message = f"exit code {result.returncode}"
        status = "failed"
    elif not cases:
        return [junit.Case(result.binary, result.binary, "passed", result.seconds, output=tail)]
    else:
        return cases
    detail = "\n\n".join(part for part in (result.backtrace, tail) if part)
    name = result.binary if not cases else f"{result.binary} (process)"
    return [*cases, junit.Case(result.binary, name, status, result.seconds, message, detail)]


def _failed_to_run(binary: Path, framework: Framework, why: str, seconds: float) -> BinaryResult:
    result = BinaryResult(binary.name, framework, -1, seconds, notes=[why])
    result.cases = [junit.Case(binary.name, binary.name, "error", seconds, why)]
    return result


def _tail(text: str, lines: int = 40) -> str:
    return "\n".join(text.rstrip().splitlines()[-lines:])


def all_cases(results: Sequence[BinaryResult]) -> list[junit.Case]:
    return [case for result in results for case in result.cases]
