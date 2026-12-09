# qtk — QNX Target Kit

One host-side command for working with a **QNX 8.0** target over SSH: run programs, read the
system log, see processes and who is blocked on whom, grab a bug report, and measure the **code
coverage of your own code while it runs on QNX**, with a threshold that fails CI.

```
$ qtk cov run build/test_ringbuf            # runs on the QNX target, brings .gcda files home
$ qtk cov report --build-dir build --fail-under 90 --html build/coverage
```

Built for the QNX Global Hackathon, category **Developer Tooling & Host Tools**. Apache-2.0.

## Why this is QNX-specific

Most of qtk exists because QNX does things its own way, and each piece was checked on a real
QNX 8.0 target rather than assumed:

- **Coverage on the target.** `qcc` rejects gcc's `--coverage` flag, and an instrumented binary
  tries to write its `.gcda` files to the *host's* build paths, which don't exist on QNX
  (`profiling:/mnt:Cannot create directory`). `qtk cov run` reads those paths out of the binary,
  sets `GCOV_PREFIX`/`GCOV_PREFIX_STRIP` so QNX's gcov runtime writes them under `/tmp`, seeds
  earlier counts so runs accumulate on the target, and copies the results back. `qtk cov report`
  then runs gcovr with the SDK's `ntox86_64-gcov`.
- **Message passing made visible.** `qtk ps --blocked` turns `pidin`'s SEND/REPLY states into
  "who is waiting on whom", e.g. `ksh (57351/1) REPLY: waiting for a reply from devc-ser8250`.
- **slog2 logs.** `qtk logs` parses `slog2info` (including its live-mode marker lines and
  multi-buffer sets like `name.pid..0`) into filterable, colourable, JSON-able entries; `-f`
  streams new ones.
- **Crash evidence.** `qtk bugreport` reads `dumper`'s own command line to find where cores go
  (`/data/var/dumper` on our image), and zips them with `pidin`, `slog2info` and system info.
- **Target quirks handled.** QNX refuses to overwrite a binary that has just run
  (`scp: dest open ... Failure`), so `qtk run` removes the old copy first; QNX's `ls` prints ISO
  dates, so core listing parses both forms.

Every parser is tested against output captured from the real target (`tests/fixtures/`).

## Commands

| Command | Does |
|---|---|
| `qtk target add/list/use/remove/check` | Manage QNX targets reachable over SSH |
| `qtk shell [command]` | Shell on the target, or run one command |
| `qtk push` / `qtk pull` | Copy files or directories to/from the target |
| `qtk run [options] BINARY [args]` | Copy a binary to the target, run it, exit with its exit code |
| `qtk ps [name] [--threads \| --blocked]` | Processes/threads from `pidin`; `--blocked` shows message-passing waits |
| `qtk logs [-f] [-l LEVEL] [-g REGEX] [-b BUFFER] [-p PID] [-n N]` | System log from `slog2info`, filtered, live with `-f` |
| `qtk bugreport [-o FILE] [--no-cores]` | Logs, processes, system info and core dumps in one zip |
| `qtk cov run [options] BINARY [args]` | Run an instrumented binary, collect its coverage into the build dir |
| `qtk cov report [--html DIR] [--cobertura FILE] [--fail-under PCT]` | Coverage report via gcovr and the SDK's gcov; CI gate |
| `qtk cov reset` | Delete collected coverage data |

Every command takes `-t/--target NAME` and `--json`. Exit codes: `run` and `cov run` return the
program's exit code; otherwise 0 = ok, 1 = error (one-line message, or coverage below
`--fail-under`), 2 = bad usage. For `run` and `cov run`, qtk's options go **before** the binary;
everything after it is passed to the program.

## Requirements

- Python 3.11+ and OpenSSH (`ssh`, `scp`) on the host.
- A QNX 8.0 target you can reach with key-based SSH.
- For building and coverage: **QNX SDP 8.0** (free for non-commercial use) with
  `qnxsdp-env.sh` sourced, so `qcc` and `ntox86_64-gcov` are on `PATH`.

**Tested with:** QNX SDP 8.0 on Ubuntu 24.04 (WSL 2 on Windows 11); target QNX 8.0.0 x86_64 in
QEMU/KVM, image built with `mkqnximage`; toolchain `qcc -Vgcc_ntox86_64` (GCC 12.2) and
`ntox86_64-gcov`; gcovr 8.9; Python 3.12. Unit tests also run on Windows and in CI. Other CPUs
(e.g. aarch64) should work with `--gcov ntoaarch64-gcov` but are untested.

## Install

```sh
git clone <this repository> qtk && cd qtk
uv tool install .          # or: pip install .
qtk --version
```

## Quick start

```sh
qtk target add vm 192.168.122.242 --user root --key ~/.ssh/id_ed25519 --default
qtk target check                      # prints the target's uname
qtk run ./hello arg1 "arg 2"          # exit code comes back
qtk ps --blocked
qtk logs -l warning -f
qtk bugreport -o report.zip
```

### Coverage in four steps

```sh
source ~/qnx800/qnxsdp-env.sh
cd examples/ringbuf
make COVERAGE=1      # qcc -fprofile-arcs -ftest-coverage, link with -fprofile-arcs
qtk cov run build/test_ringbuf
qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90 --html build/coverage
```

Your own project needs the same two flags. `qtk cov run` finds the `.gcno` files under
`--build-dir` (default: the binary's folder); run several test programs and their coverage adds
up; `qtk cov run --reset` starts fresh. If you rebuild, data from the old build is dropped
rather than merged.

In CI, `qtk cov report --fail-under N --cobertura coverage.xml` exits 1 when coverage drops.

## Evidence: a real run

`scripts/demo.sh` runs the whole tour against a QNX 8.0 VM. Its captured output is in
[`docs/demo-output.txt`](docs/demo-output.txt). The coverage part (gcovr's table borders
trimmed):

```
$ qtk cov run --reset build/test_ringbuf --quick
13 checks, 0 failed (quick)
qtk: coverage: 2 .gcda file(s) updated in build
[exit 0]

$ qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90
File                                         Lines     Exec  Cover   Missing
ringbuf.c                                       64       48    75%   12,31,54,79-81,83-85,87-93
TOTAL                                           64       48    75%
qtk: error: line coverage 75.0% is below --fail-under 90%
[exit 1]

$ qtk cov run build/test_ringbuf
32 checks, 0 failed
qtk: coverage: 2 .gcda file(s) updated in build
[exit 0]

$ qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90 --html build/coverage
ringbuf.c                                       64       62    96%   12,85
TOTAL                                           64       62    96%
HTML report: build/coverage/index.html
[exit 0]
```

The test suite has 9 end-to-end tests that run against the real target (`pytest -m e2e`):
exit codes and arguments, re-running a binary, a deliberate crash whose core lands in the bug
report, push/pull round trip, `ps`, live `logs -f` catching a freshly written slog2 entry, and the
coverage gate above. All coverage figures here are for our own example code.

## A QNX VM to try it on

`scripts/qnxvm.sh` (Linux/WSL, SDK installed) builds a headless QNX 8.0 x86_64 image with
`mkqnximage`, boots it in QEMU as a systemd service, waits for it, and adds an `ssh qnxvm` alias:

```sh
scripts/qnxvm.sh start     # also: stop | status | ip | rebuild
qtk target add vm qnxvm --default
```

## Development

```sh
uv sync
uv run pytest -m "not e2e"        # unit tests, no QNX needed
uv run ruff check && uv run ruff format --check && uv run mypy
# with the SDK sourced and a target configured:
uv run pytest -m e2e -v
```

Layout: `transport.py` is the only module that calls `ssh`/`scp`; `device.py`, `coverage.py`
and `bugreport.py` take a `Transport`, so unit tests use a fake; `parsers.py` turns `pidin` and
`slog2info` output into data; `cli.py` is argument parsing only.

This project was built with Claude Code; the project instructions (`CLAUDE.md`, `GOAL.md`), the
QNX facts learned along the way (`.claude/skills/qnx-target/SKILL.md`), hooks and test skills are
in the repo.

## Licence

Apache-2.0. QNX SDP, its tools and VM images are not included and are not redistributed.
