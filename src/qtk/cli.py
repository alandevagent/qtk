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

from qtk import __version__, bugreport, coverage, device, parsers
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
    env: dict[str, str] = {}
    for item in args.env or ():
        name, sep, value = item.partition("=")
        if not sep:
            raise QtkError(f"--env expects NAME=VALUE, got {item!r}")
        env[name] = value
    return device.RunOptions(
        args=args.args, env=env, cwd=args.cwd, keep=args.keep, timeout=args.timeout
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


# -- ps -------------------------------------------------------------------------


def cmd_ps(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    every = device.ps(make(store.resolve(args.target)))
    threads = every
    if args.name:
        needle = args.name.lower()
        threads = [t for t in every if needle in t.name.lower() or needle in t.path.lower()]
    if args.blocked:
        # Server names come from all processes, not only those matching the name filter.
        return _print_blocked(args, threads, {t.pid: t.name for t in every})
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
    args: argparse.Namespace, threads: list[parsers.ThreadInfo], names: dict[int, str]
) -> int:
    """Threads waiting on another process through QNX message passing (SEND/REPLY)."""
    rows = []
    for t in threads:
        server = t.blocked_on_pid
        if server is None:
            continue
        rows.append(
            {
                "pid": t.pid,
                "tid": t.tid,
                "name": t.name,
                "state": t.state,
                "server_pid": server,
                "server_name": names.get(server, "?"),
            }
        )
    if args.json:
        _print_json(rows)
        return 0
    if not rows:
        print("no threads are SEND- or REPLY-blocked")
        return 0
    for r in rows:
        waits = "waiting for a reply from" if r["state"] == "REPLY" else "sending to"
        print(
            f"{r['name']} ({r['pid']}/{r['tid']}) {r['state']}: {waits} "
            f"{r['server_name']} ({r['server_pid']})"
        )
    return 0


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
    _emit(args, report.to_dict(), "\n".join(lines))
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

    ps = sub.add_parser("ps", parents=[common], help="processes and threads (pidin)")
    ps.add_argument("name", nargs="?", help="only processes whose name or path contains this")
    view = ps.add_mutually_exclusive_group()
    view.add_argument("--threads", action="store_true", help="one row per thread")
    view.add_argument(
        "--blocked", action="store_true", help="who waits on whom (SEND/REPLY message passing)"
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
    args = build_parser().parse_args(argv)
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
