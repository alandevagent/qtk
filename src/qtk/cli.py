"""Command-line interface. Argument parsing and output only; logic lives in other modules."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from qtk import (
    __version__,
    bugreport,
    cores,
    coverage,
    device,
    doctor,
    fuzz,
    junit,
    memcheck,
    parsers,
    sanitize,
    testing,
    waits,
)
from qtk.errors import QtkError
from qtk.target import Target, TargetStore
from qtk.transport import SshTransport, Transport

TransportFactory = Callable[[Target], Transport]


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2))


def _emit(args: argparse.Namespace, data: Any, text: str) -> None:
    print(json.dumps(data, indent=2) if args.json else text)


# -- target ---------------------------------------------------------------------


def cmd_target_add(args: argparse.Namespace, store: TargetStore, _: TransportFactory) -> int:
    target = Target(
        name=args.name,
        host=args.host,
        user=args.user,
        port=args.port,
        key=args.key,
        ssh_options=tuple(args.ssh_option or ()),
    )
    store.add(target, make_default=args.default)
    store.save()
    _emit(args, target.to_dict(), f"added target {target.name} ({target.user}@{target.host})")
    return 0


def cmd_target_list(args: argparse.Namespace, store: TargetStore, _: TransportFactory) -> int:
    rows = [
        {**t.to_dict(), "default": t.name == store.default}
        for t in sorted(store.targets.values(), key=lambda t: t.name)
    ]
    if args.json:
        _print_json(rows)
    elif not rows:
        print("no targets; add one with: qtk target add <name> <host>")
    else:
        for row in rows:
            mark = "*" if row["default"] else " "
            print(f"{mark} {row['name']:<12} {row['user']}@{row['host']}:{row['port']}")
    return 0


def cmd_target_use(args: argparse.Namespace, store: TargetStore, _: TransportFactory) -> int:
    store.use(args.name)
    store.save()
    _emit(args, {"default": args.name}, f"default target is now {args.name}")
    return 0


def cmd_target_remove(args: argparse.Namespace, store: TargetStore, _: TransportFactory) -> int:
    store.remove(args.name)
    store.save()
    _emit(args, {"removed": args.name}, f"removed target {args.name}")
    return 0


def cmd_target_check(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    target = store.resolve(args.target)
    result = make(target).run("uname -a")
    ok = result.returncode == 0
    info = {"target": target.name, "reachable": ok, "uname": result.stdout.strip()}
    _emit(
        args,
        info,
        result.stdout.strip() if ok else f"target answered with exit {result.returncode}",
    )
    return 0 if ok else 1


# -- device ---------------------------------------------------------------------


def cmd_shell(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    command = " ".join(args.command) if args.command else None
    return make(store.resolve(args.target)).interactive(command)


def cmd_push(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    written = device.push(make(store.resolve(args.target)), Path(args.local), args.remote)
    _emit(args, {"pushed": args.local, "to": written}, f"{args.local} -> {written}")
    return 0


def cmd_pull(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    written = device.pull(make(store.resolve(args.target)), args.remote, Path(args.local))
    _emit(args, {"pulled": args.remote, "to": str(written)}, f"{args.remote} -> {written}")
    return 0


def _run_options(args: argparse.Namespace) -> device.RunOptions:
    """RunOptions from the flags shared by `run` and `cov run`."""
    return device.RunOptions(
        args=args.args, env=_env(args.env), cwd=args.cwd, keep=args.keep, timeout=args.timeout
    )


def cmd_run(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    options = _run_options(args)
    result = device.run(
        make(store.resolve(args.target)), Path(args.binary), options, stream=not args.json
    )
    if args.json:
        _print_json(
            {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
        )
    return result.returncode


# -- test -----------------------------------------------------------------------

# Commands whose program arguments come after `--` (they take several binaries).
_DASHDASH_COMMANDS = frozenset({"test", "memcheck", "sanitize"})


def _env(items: Sequence[str] | None) -> dict[str, str]:
    env: dict[str, str] = {}
    for item in items or ():
        name, sep, value = item.partition("=")
        if not sep:
            raise QtkError(f"--env expects NAME=VALUE, got {item!r}")
        env[name] = value
    return env


def cmd_test(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    target = store.resolve(args.target)
    options = testing.TestOptions(
        framework=args.framework,
        args=args.program_args,
        env=_env(args.env),
        timeout=args.timeout,
        backtrace=not args.no_backtrace,
    )

    def progress(message: str) -> None:
        if not args.json:
            print(message, file=sys.stderr)

    results = testing.run_tests(
        make(target),
        [Path(b) for b in args.binaries],
        options,
        backtracer=lambda core, binary: cores.backtrace(core, binary, gdb=args.gdb),
        progress=progress,
    )
    cases = testing.all_cases(results)
    if args.junit:
        junit.write(Path(args.junit), cases, name=f"qtk test on {target.name}")
    totals = junit.summary(cases)
    passed = all(r.passed for r in results)
    if args.json:
        _print_json(
            {"passed": passed, "summary": totals, "binaries": [r.to_dict() for r in results]}
        )
    else:
        _print_test_results(results)
        failed = totals["failures"] + totals["errors"]
        print(
            f"\n{'PASSED' if passed else 'FAILED'}: {_plural(totals['tests'], 'test')}, "
            f"{failed} failed, {totals['skipped']} skipped, "
            f"in {_plural(len(results), 'binary', 'binaries')}"
            + (f"; JUnit report: {args.junit}" if args.junit else "")
        )
    return 0 if passed else 1


def _plural(n: int, word: str, many: str = "") -> str:
    return f"{n} {word}" if n == 1 else f"{n} {many or word + 's'}"


def _print_test_results(results: Sequence[testing.BinaryResult]) -> None:
    for result in results:
        counts = junit.summary(result.cases)
        bad = counts["failures"] + counts["errors"]
        mark = "PASS" if result.passed else "FAIL"
        print(
            f"{mark}  {result.binary}  [{result.framework}]  {_plural(counts['tests'], 'test')}, "
            f"{bad} failed, {counts['skipped']} skipped  ({result.seconds:.1f}s)"
        )
        for case in result.cases:
            if case.status not in ("failed", "error"):
                continue
            headline = case.message.splitlines()[0] if case.message else case.status
            print(f"  x {case.suite}.{case.name}: {headline}")
            for line in case.detail.splitlines()[:30]:
                print(f"      {line}")
        for note in result.notes:
            print(f"  note: {note}")


# -- memcheck -------------------------------------------------------------------


def cmd_memcheck(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    target = store.resolve(args.target)
    options = memcheck.MemcheckOptions(
        args=args.program_args, env=_env(args.env), timeout=args.timeout, depth=args.depth
    )
    result = memcheck.run(make(target), Path(args.binary), options, addr2line=args.addr2line)
    case = result.junit_case(fail_on_leak=args.fail_on_leak)
    if args.junit:
        junit.write(Path(args.junit), [case], name=f"qtk memcheck on {target.name}")
    if args.json:
        _print_json(result.to_dict() | {"passed": case.status == "passed"})
    else:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        print(f"\n== librcheck: {result.binary} exited with {result.returncode}")
        for site in result.sites:
            print(memcheck.describe(site))
        for note in result.notes:
            print(f"note: {note}")
        print(
            f"{_plural(result.leak_count, 'leak')}, {result.leaked_bytes} bytes"
            if result.sites
            else "no leaks"
        )
    return 0 if case.status == "passed" else 1


# -- forward / reverse ----------------------------------------------------------

# Hosts go into an ssh -L/-R spec: plain names or IPv4 only, never an option or a ':'.
_HOST_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def _port(text: str) -> int:
    if not text.isdigit() or not 0 < int(text) < 65536:
        raise QtkError(f"not a port number: {text!r}")
    return int(text)


def _endpoint(text: str, default_host: str) -> tuple[str, int]:
    """[HOST:]PORT"""
    host, sep, port = text.rpartition(":")
    host = host if sep else default_host
    if not _HOST_RE.match(host):
        raise QtkError(f"not a host name or IPv4 address: {host!r}")
    return host, _port(port)


def cmd_forward(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    target = store.resolve(args.target)
    listen_host, listen_port = _endpoint(args.listen, "127.0.0.1")
    to_host, to_port = _endpoint(args.to, "127.0.0.1")
    if args.command == "forward":
        flag, text = (
            "-L",
            f"{listen_host}:{listen_port} (host) -> {to_host}:{to_port} on {target.name}",
        )
    else:
        flag, text = (
            "-R",
            f"{listen_host}:{listen_port} on {target.name} -> {to_host}:{to_port} (host)",
        )
    data = {
        "direction": args.command,
        "listen": [listen_host, listen_port],
        "to": [to_host, to_port],
    }
    if args.json:
        _print_json(data | {"target": target.name})
        sys.stdout.flush()
    else:
        print(f"forwarding {text}; Ctrl+C to stop", file=sys.stderr)
    try:
        code = make(target).forward(flag, f"{listen_host}:{listen_port}:{to_host}:{to_port}")
    except KeyboardInterrupt:
        return 0  # Ctrl+C is how a tunnel is meant to end
    if code != 0:
        raise QtkError(f"ssh ended the tunnel (exit code {code}); see its message above")
    return 0


# -- sanitize -------------------------------------------------------------------


def cmd_sanitize(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    target = store.resolve(args.target)
    options = sanitize.SanitizeOptions(
        args=args.program_args, env=_env(args.env), timeout=args.timeout
    )
    result = sanitize.run(make(target), Path(args.binary), options, addr2line=args.addr2line)
    if args.junit:
        junit.write(Path(args.junit), [result.junit_case()], name=f"qtk sanitize on {target.name}")
    if args.json:
        _print_json(result.to_dict())
        return 0 if result.passed else 1
    sys.stdout.write(result.stdout)
    for finding in result.findings:
        location = f" at {finding.location}" if finding.location else ""
        print(f"\n{finding.tool}: {finding.kind}{location}")
        for frame in finding.stack:
            print(f"  at {frame}")
    for note in result.notes:
        print(f"note: {note}")
    if result.findings:
        print(f"\n{_plural(len(result.findings), 'finding')}; full reports with --json or --junit")
    elif result.returncode != 0:
        sys.stderr.write(result.stderr)
        print(f"{result.binary} exited with {result.returncode}")
    else:
        print("no findings")
    return 0 if result.passed else 1


# -- doctor ---------------------------------------------------------------------

_MARK = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL"}


def cmd_doctor(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    try:
        target = store.resolve(args.target)
    except QtkError as exc:
        fix = "qtk target add <name> <host>"
        checks = [doctor.Check("target", "fail", str(exc), fix, "every target command")]
        checks += doctor.host_checks(None)
    else:
        checks = [doctor.Check("target", "ok", f"{target.name} ({target.host})")]
        checks += doctor.run(make(target))
    failed = any(c.status == "fail" for c in checks)
    if args.json:
        _print_json({"ok": not failed, "checks": [c.to_dict() for c in checks]})
        return 1 if failed else 0
    for check in checks:
        print(f"{_MARK[check.status]}  {check.name:<10} {check.detail}")
        if check.status != "ok" and check.fix:
            needed = f" (needed by {check.needed_by})" if check.needed_by else ""
            print(f"      {'':<10} fix: {check.fix}{needed}")
    warnings = _plural(sum(c.status == "warn" for c in checks), "warning")
    failures = _plural(sum(c.status == "fail" for c in checks), "failure")
    print(f"\nFAILED: {failures}, {warnings}" if failed else f"\nready: {warnings}")
    return 1 if failed else 0


# -- fuzz -----------------------------------------------------------------------


def cmd_fuzz(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    target = store.resolve(args.target)
    afl = args.afl_fuzz or os.environ.get("QTK_AFL_FUZZ")
    if not afl:
        raise QtkError("give afl-fuzz built for QNX with --afl-fuzz or $QTK_AFL_FUZZ")
    binary = Path(args.binary)
    options = fuzz.FuzzOptions(
        seconds=args.time,
        seeds=Path(args.seeds) if args.seeds else None,
        dictionary=Path(args.dict) if args.dict else None,
        exec_timeout_ms=args.exec_timeout,
        replay=args.replay,
    )

    def progress(message: str) -> None:
        if not args.json:
            print(message, file=sys.stderr)

    result = fuzz.run(
        make(target),
        binary,
        Path(afl),
        Path(args.out or f"fuzz-{binary.name}"),
        options,
        addr2line=args.addr2line,
        progress=progress,
    )
    if args.junit:
        junit.write(Path(args.junit), result.junit_cases(), name=f"qtk fuzz on {target.name}")
    if args.json:
        _print_json(result.to_dict())
        return 0 if result.passed else 1
    print(", ".join(f"{k} {result.stats[k]}" for k in fuzz.SUMMARY_STATS if k in result.stats))
    for group in result.groups:
        print(f"\n{_plural(len(group.inputs), 'crash', 'crashes')}: {group.headline()}")
        for frame in group.stack[:6]:
            print(f"  at {frame}")
        print(f"  e.g. {result.out_dir / 'crashes' / group.inputs[0].split(',')[0]}*")
    for note in result.notes:
        print(f"note: {note}")
    if result.hangs:
        print(f"{_plural(len(result.hangs), 'input')} timed out: {result.out_dir / 'hangs'}")
    verdict = "no crashes" if result.passed else _plural(len(result.crashes), "crash", "crashes")
    print(f"\n{'PASSED' if result.passed else 'FAILED'}: {verdict}; results in {result.out_dir}")
    return 0 if result.passed else 1


# -- ps -------------------------------------------------------------------------


def cmd_ps(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    transport = make(store.resolve(args.target))
    every = device.ps(transport)
    threads = every
    if args.name:
        needle = args.name.lower()
        threads = [t for t in every if needle in t.name.lower() or needle in t.path.lower()]
    if args.blocked or args.fail_on_deadlock:
        # Names and deadlocks come from all processes, not only those matching the name filter.
        return _print_blocked(args, threads, every, lambda: device.ps(transport))
    if args.threads:
        if args.json:
            _print_json([t.to_dict() for t in threads])
            return 0
        print(
            f"{'PID':>8} {'TID':>4} {'PRIO':>5} {'STATE':<12} {'BLOCKED':<14} {'THREAD':<20} NAME"
        )
        for t in threads:
            prio = f"{t.priority}{t.policy[0].lower()}"
            print(
                f"{t.pid:>8} {t.tid:>4} {prio:>5} {t.state:<12} {t.blocked_on[:14]:<14} "
                f"{t.thread_name[:20]:<20} {t.name}"
            )
        return 0
    procs = parsers.group_processes(threads)
    if args.json:
        _print_json([p.to_dict() for p in procs])
        return 0
    print(f"{'PID':>8} {'PPID':>8} {'UID':>5} {'THR':>4}  {'STATES':<28} PATH")
    for p in procs:
        states = ",".join(f"{s}:{n}" if n > 1 else s for s, n in sorted(p.states.items()))
        print(f"{p.pid:>8} {p.ppid:>8} {p.uid:>5} {len(p.threads):>4}  {states[:28]:<28} {p.path}")
    return 0


def _print_blocked(
    args: argparse.Namespace,
    threads: list[parsers.ThreadInfo],
    every: list[parsers.ThreadInfo],
    list_again: Callable[[], list[parsers.ThreadInfo]],
) -> int:
    """Threads waiting on another process (SEND/REPLY) or on a mutex, and any deadlock."""
    names = {t.pid: t.name for t in every}
    rows = waits.find_waits(threads)
    shown = {t.pid for t in threads}
    found = [d for d in waits.find_deadlocks(every) if d.pids & shown]
    if found:
        # pidin does not stop the system while it reads, so keep only what a second
        # listing still shows.
        found = waits.confirmed(found, waits.find_deadlocks(list_again()))
    status = 1 if args.fail_on_deadlock and any(d.certain for d in found) else 0
    if args.json:
        _print_json(
            {
                "waits": [w.to_dict(names) for w in rows],
                "deadlocks": [d.to_dict(names) for d in found],
            }
        )
        return status
    if not rows:
        print("no threads are blocked on another process or on a mutex")
    for w in rows:
        t = w.thread
        if w.on_tid is not None:
            what = f"waiting for a mutex held by {names.get(w.on_pid, '?')} ({w.on_pid}/{w.on_tid})"
        elif t.state == "REPLY":
            what = f"waiting for a reply from {names.get(w.on_pid, '?')} ({w.on_pid})"
        else:
            what = f"sending to {names.get(w.on_pid, '?')} ({w.on_pid})"
        print(f"{t.name} ({t.pid}/{t.tid}) {t.state}: {what}")
    for d in found:
        print()
        for line in _describe_deadlock(d, names):
            print(line)
    return status


def _describe_deadlock(d: waits.Deadlock, names: dict[int, str]) -> list[str]:
    def who(w: waits.Wait) -> str:
        return f"{w.thread.name} ({w.thread.pid}/{w.thread.tid})"

    chain = " -> ".join(who(w) for w in (*d.cycle, d.cycle[0]))
    if not d.certain:
        free = ", ".join(f"{names.get(pid, '?')}: {n}" for pid, n in sorted(d.free_threads.items()))
        return [
            f"SEND CYCLE: {chain}",
            "  these processes wait on each other by message; a deadlock unless one of their",
            f"  other threads answers (threads outside the cycle: {free})",
        ]
    lines = [f"DEADLOCK: {chain}"]
    if all(w.on_tid is not None for w in d.cycle):
        lines.append("  each thread holds a mutex the next one waits for")
    else:
        lines.append(
            "  each waits on the next, and none of these processes has a thread left to answer"
        )
    lines.append("  (only a timeout or a signal can end it)")
    if d.behind:
        lines.append("  also stuck behind it: " + ", ".join(who(w) for w in d.behind))
    return lines


# -- logs -----------------------------------------------------------------------

_COLORS = {0: "\033[1;41m", 1: "\033[1;31m", 2: "\033[31m", 3: "\033[33m", 4: "\033[36m"}
_DIM, _RESET = "\033[2m", "\033[0m"


def _use_color() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ


def format_log(entry: parsers.LogEntry, *, color: bool) -> str:
    stamp = time.strftime("%b %d %H:%M:%S", time.localtime(entry.time))
    millis = f"{entry.time % 1:.3f}"[1:]
    source = f"{entry.buffer_set}[{entry.pid}]" if entry.pid is not None else entry.buffer_set
    sev = entry.severity[:4]
    line = f"{stamp}{millis} {sev:<4} {source} {entry.buffer}: {entry.message}"
    if not color:
        return line
    tint = _COLORS.get(entry.level, _DIM if entry.level >= 6 else "")
    return f"{tint}{line}{_RESET}" if tint else line


def _non_negative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError(f"must be 0 or more, got {number}")
    return number


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, got {number}")
    return number


def cmd_logs(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    if args.follow and args.tail is not None:
        raise QtkError("--tail cannot be combined with --follow")
    try:
        max_level = parsers.severity_level(args.level)
        pattern = re.compile(args.grep, re.IGNORECASE) if args.grep else None
    except (ValueError, re.error) as exc:
        raise QtkError(str(exc)) from None
    log_filter = device.LogFilter(max_level=max_level, pattern=pattern, pid=args.pid)
    transport = make(store.resolve(args.target))
    color = _use_color() and not args.json
    if args.follow:
        for entry in device.follow_logs(
            transport, log_filter, buffers=args.buffer or (), history=args.history
        ):
            print(json.dumps(entry.to_dict()) if args.json else format_log(entry, color=color))
            sys.stdout.flush()
        return 0
    entries = device.logs(transport, log_filter, buffers=args.buffer or ())
    if args.tail is not None:
        entries = entries[max(0, len(entries) - args.tail) :]  # --tail 0 gives none
    if args.json:
        _print_json([e.to_dict() for e in entries])
    else:
        for entry in entries:
            print(format_log(entry, color=color))
    return 0


# -- bugreport ------------------------------------------------------------------


def cmd_bugreport(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    target = store.resolve(args.target)
    out = Path(args.output or f"bugreport-{target.name}-{time.strftime('%Y%m%d-%H%M%S')}.zip")
    quiet = args.json

    def progress(message: str) -> None:
        if not quiet:
            print(message, file=sys.stderr)

    report = bugreport.collect(
        make(target),
        out,
        include_cores=not args.no_cores,
        max_core_bytes=args.max_core_mb * 1024 * 1024,
        progress=progress,
        binaries=_symbol_files(args.binary or [], args.symbols),
        backtracer=lambda core, binary: cores.backtrace(core, binary, gdb=args.gdb),
    )
    failed = [c for c in report.commands if c["exit_code"] != 0]
    lines = [f"wrote {out}"]
    lines.append(f"  {len(report.commands) - len(failed)}/{len(report.commands)} commands ok")
    if args.no_cores:
        lines.append("  core dumps: not collected (--no-cores)")
    elif report.dump_dir:
        lines.append(f"  core dumps in {report.dump_dir}: {len(report.cores)} included")
    else:
        lines.append("  core dumps: dumper not running or has no -d directory")
    if report.skipped_cores:
        lines.append(f"  skipped: {', '.join(report.skipped_cores)}")
    if report.backtraces:
        lines.append(f"  backtraces: {', '.join(report.backtraces)}")
    for error in report.backtrace_errors:
        lines.append(f"  no backtrace: {error}")
    _emit(args, report.to_dict(), "\n".join(lines))
    return 0


def _symbol_files(binaries: list[str], symbols: str | None) -> dict[str, Path]:
    """Program name -> local binary, from --binary files and the files in --symbols DIR."""
    found: dict[str, Path] = {}
    if symbols:
        folder = Path(symbols)
        if not folder.is_dir():
            raise QtkError(f"no such directory: {folder}")
        found |= {p.name: p for p in folder.iterdir() if p.is_file()}
    for name in binaries:
        path = Path(name)
        if not path.is_file():
            raise QtkError(f"no such file: {path}")
        found[path.name] = path
    return found


def cmd_backtrace(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    core, binary = Path(args.core), Path(args.binary)
    for path in (core, binary):
        if not path.is_file():
            raise QtkError(f"no such file: {path}")
    text = cores.backtrace(core, binary, gdb=args.gdb)
    _emit(args, {"core": str(core), "binary": str(binary), "backtrace": text}, text)
    return 0


# -- cov ------------------------------------------------------------------------


def cmd_cov_run(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    binary = Path(args.binary)
    build_dir = Path(args.build_dir) if args.build_dir else binary.parent
    result = coverage.run(
        make(store.resolve(args.target)),
        binary,
        build_dir,
        _run_options(args),
        stream=not args.json,
        reset_first=args.reset,
    )
    notes = [f"qtk: coverage: {len(result.updated)} .gcda file(s) updated in {build_dir}"]
    if result.stale:
        notes.append(f"qtk: coverage: dropped data from an older build: {', '.join(result.stale)}")
    if result.missing:
        notes.append(
            f"qtk: coverage: no data for {', '.join(result.missing)} "
            "(did the program crash or call _exit?)"
        )
    if result.unmatched:
        notes.append(f"qtk: coverage: ignored, outside {build_dir}: {', '.join(result.unmatched)}")
    if args.json:
        _print_json(result.to_dict())
    else:
        print("\n".join(notes), file=sys.stderr)
    return result.returncode


def cmd_cov_report(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    options = coverage.ReportOptions(
        build_dir=Path(args.build_dir),
        root=Path(args.root),
        html=Path(args.html) if args.html else None,
        cobertura=Path(args.cobertura) if args.cobertura else None,
        fail_under=args.fail_under,
        gcov=args.gcov,
        exclude=args.exclude or (),
    )
    summary = coverage.report(options)
    passed = options.fail_under is None or summary.line_percent >= options.fail_under
    data = summary.to_dict() | {"fail_under": options.fail_under, "passed": passed}
    lines = [summary.text.rstrip()]
    if options.html_index is not None:
        data["html"] = str(options.html_index)
        lines.append(f"HTML report: {options.html_index}")
    if options.cobertura is not None:
        data["cobertura"] = str(options.cobertura)
    _emit(args, data, "\n".join(lines))
    if not passed:
        sys.stdout.flush()  # keep the table above the verdict when both go to one log
        print(
            f"qtk: error: line coverage {summary.line_percent:.1f}% "
            f"is below --fail-under {options.fail_under:g}%",
            file=sys.stderr,
        )
        return 1
    return 0


def cmd_cov_reset(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    removed = coverage.reset(Path(args.build_dir))
    _emit(args, {"removed": [str(p) for p in removed]}, f"removed {len(removed)} .gcda file(s)")
    return 0


def _percent(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 100:
        raise argparse.ArgumentTypeError(f"must be between 0 and 100, got {value}")
    return number


# -- parser ---------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-t", "--target", help="target name (default: configured default)")
    common.add_argument("--json", action="store_true", help="machine-readable output")

    parser = argparse.ArgumentParser(
        prog="qtk", description="QNX Target Kit: device commands and code coverage for QNX 8.0."
    )
    parser.add_argument("--version", action="version", version=f"qtk {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    target = sub.add_parser("target", help="manage QNX targets")
    tsub = target.add_subparsers(dest="target_command", required=True, metavar="ACTION")
    add = tsub.add_parser("add", parents=[common], help="add or replace a target")
    add.add_argument("name")
    add.add_argument("host")
    add.add_argument("-u", "--user", default="root")
    add.add_argument("-p", "--port", type=int, default=22)
    add.add_argument("-i", "--key", help="SSH private key file")
    add.add_argument("-o", "--ssh-option", action="append", help="extra ssh -o option (repeatable)")
    add.add_argument("--default", action="store_true", help="make it the default target")
    add.set_defaults(func=cmd_target_add)
    tsub.add_parser("list", parents=[common], help="list targets").set_defaults(
        func=cmd_target_list
    )
    use = tsub.add_parser("use", parents=[common], help="set the default target")
    use.add_argument("name")
    use.set_defaults(func=cmd_target_use)
    rm = tsub.add_parser("remove", parents=[common], help="remove a target")
    rm.add_argument("name")
    rm.set_defaults(func=cmd_target_remove)
    check = tsub.add_parser("check", parents=[common], help="check the target answers over SSH")
    check.set_defaults(func=cmd_target_check)

    shell = sub.add_parser("shell", parents=[common], help="open a shell (or run a command)")
    shell.add_argument("command", nargs=argparse.REMAINDER)
    shell.set_defaults(func=cmd_shell)

    push = sub.add_parser("push", parents=[common], help="copy a file or directory to the target")
    push.add_argument("local")
    push.add_argument("remote", help="remote path; ending in / keeps the local name")
    push.set_defaults(func=cmd_push)

    pull = sub.add_parser("pull", parents=[common], help="copy a file or directory from the target")
    pull.add_argument("remote")
    pull.add_argument("local", nargs="?", default=".")
    pull.set_defaults(func=cmd_pull)

    running = argparse.ArgumentParser(add_help=False)
    running.add_argument("binary")
    running.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the binary")
    running.add_argument(
        "-e", "--env", action="append", help="NAME=VALUE for the program (repeatable)"
    )
    running.add_argument("--cwd", help="working directory on the target")
    running.add_argument("--keep", action="store_true", help="leave the binary on the target")
    running.add_argument("--timeout", type=float, help="seconds before giving up")

    run = sub.add_parser(
        "run",
        parents=[common, running],
        help="copy a binary to the target and run it",
        description="Options go before BINARY; everything after it is passed to the program.",
    )
    run.set_defaults(func=cmd_run)

    test = sub.add_parser(
        "test",
        parents=[common],
        help="run test binaries on the target; JUnit report, crash backtraces",
        description="Arguments after `--` are passed to every test binary.",
    )
    test.add_argument("binaries", nargs="+", metavar="BINARY")
    test.add_argument(
        "--framework",
        choices=testing.FRAMEWORKS,
        default="auto",
        help="how to read results (default: detect GoogleTest/Catch2/CppUTest, else exit code)",
    )
    test.add_argument("--junit", metavar="FILE", help="write a merged JUnit XML report")
    test.add_argument(
        "--timeout", type=float, default=300.0, help="seconds per binary, enforced on the target"
    )
    test.add_argument(
        "-e", "--env", action="append", help="NAME=VALUE for the programs (repeatable)"
    )
    test.add_argument("--no-backtrace", action="store_true", help="don't fetch cores of crashes")
    test.add_argument("--gdb", help="gdb for backtraces (default: the SDK's, e.g. ntox86_64-gdb)")
    test.set_defaults(func=cmd_test, program_args=[])

    mem = sub.add_parser(
        "memcheck",
        parents=[common],
        help="run a program under librcheck and report memory leaks with their stacks",
        description="Arguments after `--` are passed to the program.",
    )
    mem.add_argument("binary")
    mem.add_argument(
        "--fail-on-leak", action="store_true", help="exit 1 when anything leaked (CI gate)"
    )
    mem.add_argument("--junit", metavar="FILE", help="write the result as JUnit XML")
    mem.add_argument("--depth", type=int, default=8, help="stack frames kept per allocation")
    mem.add_argument("--timeout", type=float, default=300.0, help="seconds, enforced on the target")
    mem.add_argument("-e", "--env", action="append", help="NAME=VALUE for the program (repeatable)")
    mem.add_argument("--addr2line", help="addr2line to use (default: the SDK's)")
    mem.set_defaults(func=cmd_memcheck, program_args=[])

    fwd = sub.add_parser(
        "forward",
        parents=[common],
        help="tunnel a host port to a port on the target (ssh -L)",
        description="LISTEN is [HOST:]PORT on this machine (default host 127.0.0.1); TO is "
        "[HOST:]PORT as seen from the target (default 127.0.0.1, the target itself).",
    )
    fwd.add_argument("listen", metavar="LISTEN")
    fwd.add_argument("to", metavar="TO")
    fwd.set_defaults(func=cmd_forward)
    rev = sub.add_parser(
        "reverse",
        parents=[common],
        help="tunnel a port on the target back to this machine (ssh -R)",
        description="LISTEN is [HOST:]PORT on the target (default host 127.0.0.1); TO is "
        "[HOST:]PORT as seen from this machine (default 127.0.0.1).",
    )
    rev.add_argument("listen", metavar="LISTEN")
    rev.add_argument("to", metavar="TO")
    rev.set_defaults(func=cmd_forward)

    san = sub.add_parser(
        "sanitize",
        parents=[common],
        help="run an ASan/UBSan build on the target and report its findings",
        description="Build with -fsanitize=address,undefined and link -lasan -lubsan. "
        "Arguments after `--` are passed to the program.",
    )
    san.add_argument("binary")
    san.add_argument("--junit", metavar="FILE", help="write the result as JUnit XML")
    san.add_argument("--timeout", type=float, default=300.0, help="seconds, enforced on the target")
    san.add_argument("-e", "--env", action="append", help="NAME=VALUE for the program (repeatable)")
    san.add_argument("--addr2line", help="addr2line to use (default: the SDK's)")
    san.set_defaults(func=cmd_sanitize, program_args=[])

    doc = sub.add_parser(
        "doctor",
        parents=[common],
        help="check the host and the target have what qtk needs",
        description="Checks SSH, the QNX release, free memory and /tmp space, dumper and "
        "librcheck on the target, and the SDK tools on the host; prints how to fix each "
        "problem and which commands it affects. Exit 1 only when nothing can work.",
    )
    doc.set_defaults(func=cmd_doctor)

    fz = sub.add_parser(
        "fuzz",
        parents=[common],
        help="fuzz a program on the target with AFL++ and group the crashes",
        description="Runs afl-fuzz built for QNX on the target for --time seconds, copies the "
        "results (crashes, hangs, corpus, fuzzer_stats) to --out and replays each crash for a "
        "stack. Build the target with AFL++'s compiler wrapper; with -fsanitize=address the "
        "replays report ASan findings. Fails (exit 1) when anything crashed.",
    )
    fz.add_argument("binary")
    fz.add_argument("--afl-fuzz", help="afl-fuzz built for QNX (default: $QTK_AFL_FUZZ)")
    fz.add_argument("--seeds", metavar="DIR", help="folder of starting inputs")
    fz.add_argument("--dict", metavar="FILE", help="AFL++ dictionary of tokens")
    fz.add_argument("--time", type=_positive, default=600, help="seconds to fuzz (default 600)")
    fz.add_argument(
        "--exec-timeout", type=_positive, default=2000, help="ms before an input is a hang"
    )
    fz.add_argument(
        "--replay",
        type=_non_negative,
        default=fuzz.DEFAULT_REPLAY,
        help=f"crashes to replay for a stack (default {fuzz.DEFAULT_REPLAY})",
    )
    fz.add_argument("-o", "--out", metavar="DIR", help="results folder (default fuzz-BINARY)")
    fz.add_argument("--junit", metavar="FILE", help="write one test case per crash site")
    fz.add_argument("--addr2line", help="addr2line to use (default: the SDK's)")
    fz.set_defaults(func=cmd_fuzz)

    cov = sub.add_parser("cov", help="code coverage of programs run on the target")
    csub = cov.add_subparsers(dest="cov_command", required=True, metavar="ACTION")
    crun = csub.add_parser(
        "run",
        parents=[common, running],
        help="run an instrumented binary and collect its .gcda files",
        description="Options go before BINARY; everything after it is passed to the program.",
    )
    crun.add_argument(
        "--build-dir", help="where the .gcno files are (default: the binary's directory)"
    )
    crun.add_argument("--reset", action="store_true", help="discard earlier coverage data first")
    crun.set_defaults(func=cmd_cov_run)
    crep = csub.add_parser("report", parents=[common], help="coverage report with gcovr")
    crep.add_argument("--build-dir", default=".", help="where the .gcno/.gcda files are")
    crep.add_argument("--root", default=".", help="source root; only files under it are reported")
    crep.add_argument("--html", metavar="DIR", help="write an HTML report into DIR")
    crep.add_argument("--cobertura", metavar="FILE", help="write Cobertura XML (for CI)")
    crep.add_argument(
        "--fail-under", type=_percent, metavar="PCT", help="exit 1 if line coverage is below PCT"
    )
    crep.add_argument("--gcov", help=f"gcov to use (default: {coverage.DEFAULT_GCOV} from the SDK)")
    crep.add_argument(
        "--exclude",
        action="append",
        help="regex of files to leave out, matched by gcovr against the path as seen from the "
        "current directory, so prefer '.*name' forms (repeatable)",
    )
    crep.set_defaults(func=cmd_cov_report)
    creset = csub.add_parser("reset", parents=[common], help="delete collected .gcda files")
    creset.add_argument("--build-dir", default=".")
    creset.set_defaults(func=cmd_cov_reset)

    bt = sub.add_parser(
        "backtrace", parents=[common], help="stack of a QNX core dump (SDK gdb, on the host)"
    )
    bt.add_argument("core", help="core file, e.g. from qtk bugreport or /data/var/dumper")
    bt.add_argument("binary", help="the unstripped binary that crashed")
    bt.add_argument("--gdb", help="gdb to use (default: the SDK's, e.g. ntox86_64-gdb)")
    bt.set_defaults(func=cmd_backtrace)

    ps = sub.add_parser("ps", parents=[common], help="processes and threads (pidin)")
    ps.add_argument("name", nargs="?", help="only processes whose name or path contains this")
    view = ps.add_mutually_exclusive_group()
    view.add_argument("--threads", action="store_true", help="one row per thread")
    view.add_argument(
        "--blocked",
        action="store_true",
        help="who waits on whom (SEND/REPLY message passing, mutexes), and any deadlock",
    )
    ps.add_argument(
        "--fail-on-deadlock",
        action="store_true",
        help="like --blocked, and exit 1 when a deadlock is found",
    )
    ps.set_defaults(func=cmd_ps)

    logs = sub.add_parser("logs", parents=[common], help="system log (slog2info)")
    logs.add_argument("-f", "--follow", action="store_true", help="stream new log entries")
    logs.add_argument(
        "--history", action="store_true", help="with --follow, print older entries first"
    )
    logs.add_argument(
        "-l", "--level", default="debug2", help="show this severity and worse (e.g. warning)"
    )
    logs.add_argument("-g", "--grep", help="regex on buffer names and message (case-insensitive)")
    logs.add_argument("-b", "--buffer", action="append", help="only this buffer set (repeatable)")
    logs.add_argument("-p", "--pid", type=int, help="only entries from this process id")
    logs.add_argument(
        "-n", "--tail", type=_non_negative, help="only the last N entries (not with --follow)"
    )
    logs.set_defaults(func=cmd_logs)

    bug = sub.add_parser("bugreport", parents=[common], help="collect target state into a zip")
    bug.add_argument("-o", "--output", help="zip file (default: bugreport-<target>-<time>.zip)")
    bug.add_argument("--no-cores", action="store_true", help="don't copy core dumps")
    bug.add_argument(
        "--binary",
        action="append",
        help="unstripped local binary; its core gets a gdb backtrace (repeatable)",
    )
    bug.add_argument("--symbols", metavar="DIR", help="folder of unstripped binaries, by name")
    bug.add_argument("--gdb", help="gdb to use (default: the SDK's, e.g. ntox86_64-gdb)")
    bug.add_argument(
        "--max-core-mb",
        type=int,
        default=bugreport.MAX_CORE_BYTES // 2**20,
        help="skip core files larger than this",
    )
    bug.set_defaults(func=cmd_bugreport)

    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    store: TargetStore | None = None,
    transport_factory: TransportFactory = SshTransport,
) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    program_args: list[str] | None = None
    # `qtk test a b -- --flag`: what follows `--` goes to the programs, never to argparse
    # (whose handling of `--` differs between Python versions).
    if words and words[0] in _DASHDASH_COMMANDS and "--" in words:
        cut = words.index("--")
        words, program_args = words[:cut], words[cut + 1 :]
    args = build_parser().parse_args(words)
    if program_args is not None:
        args.program_args = program_args
    try:
        return int(args.func(args, store or TargetStore.load(), transport_factory))
    except QtkError as exc:
        print(f"qtk: error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        # Output went to a pipe that closed early (`qtk logs | head`): stop quietly.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 0
