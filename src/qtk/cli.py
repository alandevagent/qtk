"""Command-line interface. Argument parsing and output only; logic lives in other modules."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from qtk import __version__, device
from qtk.errors import QtkError
from qtk.target import Target, TargetStore
from qtk.transport import SshTransport, Transport

TransportFactory = Callable[[Target], Transport]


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
        _emit(args, rows, "")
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


def cmd_run(args: argparse.Namespace, store: TargetStore, make: TransportFactory) -> int:
    env: dict[str, str] = {}
    for item in args.env or ():
        name, sep, value = item.partition("=")
        if not sep:
            raise QtkError(f"--env expects NAME=VALUE, got {item!r}")
        env[name] = value
    options = device.RunOptions(
        args=args.args,
        env=env,
        cwd=args.cwd,
        keep=args.keep,
        timeout=args.timeout,
    )
    result = device.run(
        make(store.resolve(args.target)), Path(args.binary), options, stream=not args.json
    )
    if args.json:
        _emit(
            args,
            {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr},
            "",
        )
    return result.returncode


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

    run = sub.add_parser("run", parents=[common], help="copy a binary to the target and run it")
    run.add_argument("binary")
    run.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the binary")
    run.add_argument("-e", "--env", action="append", help="NAME=VALUE for the program (repeatable)")
    run.add_argument("--cwd", help="working directory on the target")
    run.add_argument("--keep", action="store_true", help="leave the binary on the target")
    run.add_argument("--timeout", type=float, help="seconds before giving up")
    run.set_defaults(func=cmd_run)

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
