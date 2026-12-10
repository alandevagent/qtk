"""`qtk fuzz`: run AFL++ on the target for a while, bring the results home, and replay each
crash to tell where it happens.

It needs afl-fuzz built for QNX (github.com/alanahmet/aflplusplus-qnx) and a fuzz target
built with its compiler wrapper. What it takes on QNX 8.0 (verified on the VM, see the
qnx-target skill):
- with an ASan target, afl-fuzz runs under `on -ad` (ASan refuses to start with ASLR on) with
  the SDK's libasan copied to the target, as `qtk sanitize` does;
- AFL++ names its files `id:000000,sig:06,...`; Windows cannot hold ':' in a file name, so
  the files are copied with '_' instead before they are pulled;
- crashes are replayed without core dumps: every ASan process takes about 1.8 GB, and its core
  would fill the target's disk.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qtk import device, junit, sanitize, sdk
from qtk.errors import QtkError
from qtk.transport import Transport, quote

DEFAULT_REPLAY = 20
START_ATTEMPTS = 3
FORKSERVER_LOST = "Unable to request new process from fork server"
# Shown in the text summary; the JSON output carries every line of fuzzer_stats.
SUMMARY_STATS = ("run_time", "execs_done", "corpus_count", "edges_found", "saved_crashes")
_REPLAY_ASAN = "symbolize=0:detect_leaks=0:abort_on_error=0:disable_coredump=1"


@dataclass(frozen=True)
class FuzzOptions:
    seconds: int = 600
    seeds: Path | None = None
    dictionary: Path | None = None
    exec_timeout_ms: int = 2000
    replay: int = DEFAULT_REPLAY  # crashes replayed for a stack; 0 for none


@dataclass
class CrashGroup:
    """Crashes that end in the same place."""

    kind: str
    where: str
    stack: list[str]
    inputs: list[str]
    report: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "where": self.where,
            "stack": self.stack,
            "count": len(self.inputs),
            "inputs": self.inputs,
            "report": self.report,
        }

    def headline(self) -> str:
        return self.kind + (f" at {self.where}" if self.where else "")


@dataclass
class FuzzResult:
    binary: str
    out_dir: Path
    stats: dict[str, str] = field(default_factory=dict)
    crashes: list[str] = field(default_factory=list)
    hangs: list[str] = field(default_factory=list)
    groups: list[CrashGroup] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.crashes

    def to_dict(self) -> dict[str, Any]:
        return {
            "binary": self.binary,
            "passed": self.passed,
            "out_dir": str(self.out_dir),
            "stats": self.stats,
            "crashes": self.crashes,
            "hangs": self.hangs,
            "groups": [g.to_dict() for g in self.groups],
            "notes": self.notes,
        }

    def junit_cases(self) -> list[junit.Case]:
        suite = f"fuzz {self.binary}"
        execs = self.stats.get("execs_done", "?")
        if self.passed:
            return [junit.Case(suite, f"no crashes in {execs} inputs", "passed")]
        cases = [
            junit.Case(
                suite,
                group.headline(),
                "failed",
                0.0,
                f"{len(group.inputs)} crashing input(s), e.g. {group.inputs[0]}",
                "\n".join(group.stack) + ("\n\n" + group.report if group.report else ""),
            )
            for group in self.groups
        ]
        replayed = sum(len(g.inputs) for g in self.groups)
        if replayed < len(self.crashes):
            cases.append(
                junit.Case(
                    suite,
                    "crashes not replayed",
                    "failed",
                    0.0,
                    f"{len(self.crashes) - replayed} more crashing input(s) in {self.out_dir}",
                )
            )
        return cases


def _stopped_at_start(transport: Transport, remote: str, stats: dict[str, str]) -> bool:
    """Did afl-fuzz end in its first second because the fork server went away?

    With ASan builds on QNX 8.0 this happens now and then (see aflplusplus-qnx patch 6); a new
    session started right after runs normally.
    """
    if stats.get("run_time", "0") not in ("0", "1"):
        return False
    log = transport.run(f"grep -c {quote(FORKSERVER_LOST)} {quote(remote + '/fuzz.log')}")
    return log.stdout.strip() not in ("", "0")


def parse_stats(text: str) -> dict[str, str]:
    """AFL++'s fuzzer_stats file: `name : value` lines."""
    stats: dict[str, str] = {}
    for line in text.splitlines():
        name, sep, value = line.partition(":")
        if sep and name.strip():
            stats[name.strip()] = value.strip()
    return stats


def signal_of(name: str) -> str:
    """The signal in an AFL++ crash file name (`id_000000,sig_06,...`), or ""."""
    for part in name.split(","):
        if part.startswith(("sig_", "sig:")):
            return part[4:].lstrip("0") or "0"
    return ""


def _check_file(path: Path | None, what: str) -> None:
    if path is not None and not path.is_file():
        raise QtkError(f"no such {what}: {path}")


def run(
    transport: Transport,
    binary: Path,
    afl_fuzz: Path,
    out_dir: Path,
    options: FuzzOptions,
    *,
    runner: sdk.Runner = sdk.run_tool,
    addr2line: str | None = None,
    progress: Callable[[str], None] = lambda _msg: None,
) -> FuzzResult:
    _check_file(binary, "file")
    _check_file(afl_fuzz, "afl-fuzz")
    _check_file(options.dictionary, "dictionary")
    if options.seeds is not None and not options.seeds.is_dir():
        raise QtkError(f"no such seed folder: {options.seeds}")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise QtkError(f"{out_dir} is not empty; choose another --out")
    sonames = sanitize.runtimes_needed(binary)
    asan = "libasan.so.8" in sonames
    if sonames:
        sanitize.install_runtimes(transport, binary, sonames)

    result = FuzzResult(binary.name, out_dir)
    with device.staging(transport) as remote:
        progress("copying afl-fuzz, the target and the seeds")
        _push_inputs(transport, remote, binary, afl_fuzz, options)
        command = _fuzz_command(remote, binary.name, options, asan=asan, runtimes=bool(sonames))
        for attempt in range(1, START_ATTEMPTS + 1):
            progress(f"fuzzing {binary.name} for {options.seconds}s")
            transport.run(command, timeout=options.seconds + 300)
            stats = transport.run(f"cat {quote(remote + '/out/default/fuzzer_stats')}")
            if stats.returncode != 0 or not stats.stdout.strip():
                log = transport.run(f"tail -15 {quote(remote + '/fuzz.log')}").stdout.strip()
                raise QtkError(f"afl-fuzz did not run; its log ends with:\n{log or '(no log)'}")
            result.stats = parse_stats(stats.stdout)
            if attempt == START_ATTEMPTS or not _stopped_at_start(transport, remote, result.stats):
                break
            result.notes.append("afl-fuzz lost its fork server at the start; started again")
            transport.run(f"rm -rf {quote(remote + '/out')}")
        progress("copying the results back")
        _pull_results(transport, remote, out_dir)
        result.crashes = _inputs(out_dir / "crashes")
        result.hangs = _inputs(out_dir / "hangs")
        replay = result.crashes[: options.replay]
        if replay:
            progress(f"replaying {len(replay)} crash(es)")
            result.groups = _replay(
                transport,
                remote,
                binary,
                replay,
                asan=asan,
                runtimes=bool(sonames),
                runner=runner,
                addr2line=addr2line,
                notes=result.notes,
            )
        if len(replay) < len(result.crashes):
            result.notes.append(
                f"replayed {len(replay)} of {len(result.crashes)} crashes (--replay)"
            )
    if result.crashes and not asan:
        result.notes.append("build the target with ASan for stacks and memory errors")
    return result


def _push_inputs(
    transport: Transport, remote: str, binary: Path, afl_fuzz: Path, options: FuzzOptions
) -> None:
    transport.push(afl_fuzz, f"{remote}/afl-fuzz")
    transport.push(binary, f"{remote}/{binary.name}")
    if options.dictionary is not None:
        transport.push(options.dictionary, f"{remote}/dict")
    if options.seeds is not None and any(p.is_file() for p in options.seeds.iterdir()):
        transport.push(options.seeds, f"{remote}/in")
    else:
        # AFL++ needs at least one input to start from; any byte will do.
        seed = f"mkdir -p {quote(remote + '/in')} && echo > {quote(remote + '/in/0')}"
        device.run_checked(transport, seed, "cannot create a seed")
    device.run_checked(
        transport,
        f"chmod +x {quote(remote + '/afl-fuzz')} {quote(remote + '/' + binary.name)}",
        "cannot make afl-fuzz executable",
    )


def _fuzz_command(
    remote: str, program: str, options: FuzzOptions, *, asan: bool, runtimes: bool
) -> str:
    env = ["AFL_NO_UI=1", "AFL_SKIP_CPUFREQ=1"]
    if runtimes:
        env.append(f"LD_LIBRARY_PATH={sanitize.LIB_DIR}")
    words = ["on", "-ad"] if asan else []
    words += ["env", *env, "./afl-fuzz", "-m", "none", "-t", str(options.exec_timeout_ms)]
    if options.dictionary is not None:
        words += ["-x", "dict"]
    words += ["-i", "in", "-o", "out", "-V", str(options.seconds), "--", f"./{program}"]
    # afl-fuzz exits 0 after -V seconds; a start-up failure shows as missing fuzzer_stats.
    return f"cd {quote(remote)} && {quote(*words)} > fuzz.log 2>&1; true"


def _pull_results(transport: Transport, remote: str, out_dir: Path) -> None:
    # Copy with ':' turned into '_' (see the module docstring), then pull that copy.
    copy = (
        f"cd {quote(remote)} && mkdir -p pull && cp fuzz.log out/default/fuzzer_stats pull/ && "
        "for d in crashes hangs queue; do mkdir -p pull/$d; "
        'for f in out/default/$d/id*; do [ -f "$f" ] && '
        'cp "$f" "pull/$d/$(basename "$f" | tr : _)"; done; done; true'
    )
    device.run_checked(transport, copy, "cannot collect the results")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    if out_dir.exists():
        out_dir.rmdir()  # empty (checked in run); scp creates it with the copy's contents
    transport.pull(f"{remote}/pull", out_dir)


def _inputs(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.name.startswith("id"))


def _replay(
    transport: Transport,
    remote: str,
    binary: Path,
    names: list[str],
    *,
    asan: bool,
    runtimes: bool,
    runner: sdk.Runner,
    addr2line: str | None,
    notes: list[str],
) -> list[CrashGroup]:
    groups: dict[tuple[str, str], CrashGroup] = {}
    env = [f"ASAN_OPTIONS={_REPLAY_ASAN}", "UBSAN_OPTIONS=print_stacktrace=1"]
    if runtimes:
        env.append(f"LD_LIBRARY_PATH={sanitize.LIB_DIR}")
    prefix = ["on", "-ad"] if asan else []
    for name in names:
        line = quote(*prefix, "env", *env, f"./{binary.name}", f"pull/crashes/{name}")
        replayed = transport.run(
            f"cd {quote(remote)} && ulimit -c 0 && timeout -k 5 60 {line}", timeout=120
        )
        found = sanitize.findings(
            replayed.stderr, binary, runner=runner, addr2line=addr2line, notes=notes
        )
        if found:
            first = found[0]
            kind = f"{first.tool}: {first.kind}" + _access(first.report)
            where = _own_frame(first.stack) or first.location
            stack, report = first.stack, first.report
        else:
            sig = signal_of(name)
            kind = f"signal {sig}" if sig else f"exit code {replayed.returncode}"
            if replayed.returncode == 0:
                kind += " (did not crash when replayed)"
            where, stack, report = "", [], "\n".join(replayed.stderr.splitlines()[-20:])
        group = groups.setdefault((kind, where), CrashGroup(kind, where, stack, [], report))
        group.inputs.append(name)
    # Unique notes: symbolising problems repeat once per replay.
    notes[:] = list(dict.fromkeys(notes))
    return sorted(groups.values(), key=lambda g: -len(g.inputs))


def _access(report: str) -> str:
    """ " READ" or " WRITE" from an ASan report: one bug overflows by different sizes."""
    for line in report.splitlines():
        if line.startswith(("READ of size", "WRITE of size")):
            return " " + line.split()[0]
    return ""


def _own_frame(stack: list[str]) -> str:
    """The innermost frame symbolised to a source line (`function (file:line)`); frames in the
    runtimes and unsymbolised ones read `module+0x...`."""
    return next((frame for frame in stack if "+0x" not in frame), "")
