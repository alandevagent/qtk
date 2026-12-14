# qtk — QNX Target Kit

One host-side command for working with a **QNX 8.0** target over SSH: run programs, read the
system log, see processes, who is blocked on whom and any deadlock, grab a bug report, tunnel
ports, and run
**quality gates on your own code while it runs on QNX**: unit tests with JUnit output and crash
backtraces, code coverage, memory leaks (QNX's librcheck), AddressSanitizer/UBSan and fuzzing
with AFL++, each one a CI gate. `qtk doctor` checks the setup.

```
$ qtk test --junit junit.xml build/gtest_ringbuf build/crashy    # runs on the QNX target
$ qtk cov run build/test_ringbuf && qtk cov report --build-dir build --fail-under 90
$ qtk memcheck --fail-on-leak build/leaky
$ qtk sanitize build-san/overflow -- uaf
$ qtk fuzz build/fuzz_parser --seeds seeds/ --time 600 --junit fuzz.xml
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
- **Deadlocks, found from thread states.** On QNX a blocked thread's state names what it waits
  on: a SEND- or REPLY-blocked thread names the process, a MUTEX-blocked thread names the thread
  that holds the mutex (`(0x20ccd3e010) 102035480-02` in `pidin`). `qtk ps --blocked` follows
  those waits and reports the ones that can never end, with nothing added to the programs: a
  server that sends to its own client while the client waits for its reply, or two threads
  holding each other's mutex. `--fail-on-deadlock` exits 1, so a CI job can tell a deadlock
  from a slow test. `pidin` does not say which thread of a server owes a reply, so a cycle
  through a process that still has other threads is reported as a send cycle (a possible
  deadlock), not as a deadlock. A second listing must show the same cycle before it is
  reported. [`examples/deadlock`](examples/deadlock) has both cases.
- **slog2 logs.** `qtk logs` parses `slog2info` (including its live-mode marker lines and
  multi-buffer sets like `name.pid..0`) into filterable, colourable, JSON-able entries; `-f`
  streams new ones.
- **Crash evidence.** `qtk bugreport` reads `dumper`'s own command line to find where cores go
  (`/data/var/dumper` on our image), and zips them with `pidin`, `slog2info` and system info.
  Given the unstripped binary, it adds a backtrace from the SDK's `ntox86_64-gdb` next to each
  core; `qtk backtrace CORE BINARY` does the same for one core.
- **Tests run on the target, safely.** `qtk test` runs each binary under the target's own
  `timeout` (a host-side timeout would leave the program running on QNX), reads GoogleTest,
  Catch2 or CppUTest JUnit reports back, and when a test binary dies from a signal it finds the
  fresh core `dumper` wrote (QNX compares file times in whole seconds, so "newer than the run"
  needs care) and attaches its gdb backtrace to the failure.
- **librcheck without the IDE.** QNX documents running `librcheck` from the command line, but
  says its trace is too cryptic to read by hand and points to the Momentics IDE to view it.
  `qtk memcheck` preloads it, parses the trace (a format we captured from real runs)
  and resolves leak stacks to function and line with the SDK's `addr2line`, since binaries are
  position-independent and the target has no symbolizer.
- **Sanitizers on QNX.** ASan/UBSan runtimes come with the SDK, not the target, and ASan on QNX
  needs ASLR off and at least 3 GB of RAM. `qtk sanitize` copies the runtimes over, runs the
  program under `on -ad`, and turns the module+offset stacks into source lines.
- **Fuzzing on the target.** `qtk fuzz` runs [AFL++ ported to QNX](https://github.com/alandevagent/aflplusplus-qnx)
  on the target, brings the crashes home (renamed: AFL++'s `id:000000,...` names cannot exist
  on Windows) and replays each one under ASan, so a crash becomes a source line, not just a file.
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
| `qtk ps [name] [--threads \| --blocked] [--fail-on-deadlock]` | Processes/threads from `pidin`; `--blocked` shows who waits on whom (messages and mutexes) and reports deadlocks; CI gate |
| `qtk logs [-f] [-l LEVEL] [-g REGEX] [-b BUFFER] [-p PID] [-n N]` | System log from `slog2info`, filtered, live with `-f` |
| `qtk bugreport [-o FILE] [--no-cores] [--binary BIN] [--symbols DIR]` | Logs, processes, system info and core dumps (with backtraces) in one zip |
| `qtk backtrace CORE BINARY` | Stack of a QNX core dump, from the SDK's gdb |
| `qtk test BINARY... [--junit FILE] [--timeout S] [-- args]` | Run test binaries on the target; GoogleTest/Catch2/CppUTest or exit codes; crash backtraces; CI gate |
| `qtk memcheck BINARY [--fail-on-leak] [--junit FILE] [-- args]` | Leaks found by QNX's librcheck, with symbolised stacks; CI gate |
| `qtk sanitize BINARY [--junit FILE] [-- args]` | Run an ASan/UBSan build on the target; findings with source lines; CI gate |
| `qtk fuzz BINARY --seeds DIR [--time S] [--junit FILE]` | Fuzz on the target with AFL++ for QNX; crashes grouped by source line; CI gate |
| `qtk doctor` | Check the target and the host have what each command needs, and how to fix what is missing |
| `qtk forward LISTEN TO` / `qtk reverse LISTEN TO` | Tunnel a host port to the target (`ssh -L`), or back (`ssh -R`) |
| `qtk cov run [options] BINARY [args]` | Run an instrumented binary, collect its coverage into the build dir |
| `qtk cov report [--html DIR] [--cobertura FILE] [--fail-under PCT]` | Coverage report via gcovr and the SDK's gcov; CI gate |
| `qtk cov reset` | Delete collected coverage data |

Every command takes `-t/--target NAME` and `--json`. Exit codes: `run` and `cov run` return the
program's exit code; otherwise 0 = ok, 1 = error (one-line message) or a failed gate (a failing
test, coverage below `--fail-under`, a leak with `--fail-on-leak`, a sanitizer finding, a
fuzzing crash, a `doctor` failure, a deadlock with `--fail-on-deadlock`),
2 = bad usage. For `run` and `cov run`, qtk's options go **before** the binary; everything after
it is passed to the program. `test`, `memcheck` and `sanitize` pass what follows `--` instead.

## Requirements

- Python 3.11+ and OpenSSH (`ssh`, `scp`) on the host.
- A QNX 8.0 target you can reach with key-based SSH.
- For building, coverage, backtraces and stacks: **QNX SDP 8.0** (free for non-commercial use)
  with `qnxsdp-env.sh` sourced, so `qcc`, `ntox86_64-gcov`, `ntox86_64-gdb` and
  `ntox86_64-addr2line` are on `PATH`.
- For `qtk sanitize` with AddressSanitizer: a target with at least 3 GB of RAM.
- For `qtk fuzz`: `afl-fuzz` and the `afl-qcc` compiler wrapper from
  [aflplusplus-qnx](https://github.com/alandevagent/aflplusplus-qnx).

`qtk doctor` checks all of this and says which commands each missing piece affects.

**Tested with:** QNX SDP 8.0 on Ubuntu 24.04 (WSL 2 on Windows 11); target QNX 8.0.0 x86_64 in
QEMU/KVM, image built with `mkqnximage`; toolchain `qcc -Vgcc_ntox86_64` (GCC 12.2) and
`ntox86_64-gcov`; gcovr 8.9; Python 3.12; GoogleTest 1.15.2 and Catch2 2.13.10 built with `q++`. Unit tests also run on Windows and in CI. Other CPUs
(e.g. aarch64) should work with `--gcov ntoaarch64-gcov` but are untested.

## Install

```sh
git clone https://github.com/alandevagent/qtk.git qtk && cd qtk
uv tool install .          # or: pip install .
qtk --version
```

## Quick start

```sh
qtk target add vm 192.168.122.242 --user root --key ~/.ssh/id_ed25519 --default
qtk target check                      # prints the target's uname
qtk run ./hello arg1 "arg 2"          # exit code comes back
qtk ps --blocked                      # who waits on whom, and any deadlock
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

## Quality gates

Each gate runs your program on the target and exits 1 when it fails, with `--junit` for CI.
The example programs are in `examples/buggy` (`make`, and `make SAN=1` for the sanitizer build).

```sh
qtk test --junit junit.xml --timeout 60 build/*_test     # plain programs: exit 0 = pass
qtk test build/gtest_ringbuf -- --gtest_filter='RingBuf.*'
qtk memcheck --fail-on-leak build/my_daemon -- --once
qtk sanitize build-san/my_daemon                         # -fsanitize=address,undefined
qtk fuzz build/fuzz_parser --seeds seeds/ --time 600     # AFL++ on the target
qtk bugreport --symbols build/                           # backtraces for cores of these binaries
```

- **`qtk test`** detects GoogleTest, Catch2 and CppUTest from the binary and asks each for its
  JUnit report; anything else is one test that passes when it exits 0. All reports are merged
  into one JUnit file (rebuilt from scratch; reports from the target are size-capped and refused
  if they contain a DOCTYPE). `scripts/fetch-test-frameworks.sh` fetches pinned GoogleTest and
  Catch2 sources and builds GoogleTest with `q++`; on QNX, GoogleTest programs also need
  `-lregex`. `make GTEST=1` in `examples/ringbuf` builds the GoogleTest version.
- **`qtk memcheck`** sets `LD_PRELOAD=librcheck.so` with leak dumping and allocation tracing on,
  groups leaks by allocating stack and adds them up.
- **`qtk sanitize`** needs a build compiled and linked with `-fsanitize=address,undefined`, and
  linked with `-lasan -lubsan` (qcc does not add them). UBSan findings fail the gate even though
  the program exits 0.
- **`qtk fuzz`** needs `afl-fuzz` built for QNX (`--afl-fuzz` or `$QTK_AFL_FUZZ`) and a
  target built with its wrapper: `AFL_USE_ASAN=1 afl-qcc -O1 -g -fsanitize=fuzzer` for a
  libFuzzer-style `LLVMFuzzerTestOneInput`. It fuzzes for `--time` seconds, copies crashes,
  hangs, the corpus and `fuzzer_stats` to `--out`, and replays up to `--replay` crashes (20)
  for a stack; JUnit gets one failure per crash site. `examples/fuzzme` has a planted overflow
  that it finds within a minute.
  `qtk fuzz` is the quick path for one program, from Windows or Linux. For resource managers,
  rmsan, minimised reproducers and an HTML report, use `afl-qnx` from
  [aflplusplus-qnx](https://github.com/alandevagent/aflplusplus-qnx) on the Linux host that has
  the SDK.
- **`qtk forward 8080 80`** makes the target's port 80 reachable as `localhost:8080`;
  **`qtk reverse 9000 8000`** lets the target reach the host's port 8000 as its own port 9000.
  Both stay in the foreground until Ctrl+C.

### In CI

`scripts/ci-gate.sh` runs all four gates (tests, coverage, leaks, sanitizers) for
`examples/ringbuf`, keeps going when one fails, writes JUnit, Cobertura and HTML reports plus a
summary table, and exits 1 if any gate failed. Copy it and change the build lines and binaries.
`.github/workflows/qnx-gate.yml` runs it on a **self-hosted** runner labelled `qnx` (the QNX SDK
cannot be put on GitHub's runners) and uploads the reports. Against our VM all four gates pass,
and lowering the bar shows a failing gate:

```
$ FAIL_UNDER=99 scripts/ci-gate.sh
| gate | result |
|---|---|
| tests | pass |
| coverage | **FAIL** |
| leaks | pass |
| sanitizers | pass |
failed gates: coverage
```

The workflow file itself has not run on GitHub yet; the script has, against the VM.

### Rust (not verified)

`qtk run` works as a cargo runner, the way `adb` does for Android: cargo calls it with the
built binary and the program's arguments. In `.cargo/config.toml`:

```toml
[target.x86_64-pc-nto-qnx800]
linker = "qcc"
runner = ["qtk", "run"]
```

Then `cargo +nightly run -Zbuild-std --target x86_64-pc-nto-qnx800` and `cargo test` run on the
target. QNX is a tier-3 Rust target (nightly and `-Zbuild-std` needed). **We have not checked
this with a real Rust toolchain**; the runner call itself is the same as `qtk run BINARY args`,
which is tested.

## Evidence: a real run

`scripts/demo.sh` runs the whole tour against a QNX 8.0 VM. Its captured output is in
[`docs/demo-output.txt`](docs/demo-output.txt). The gates, from that run:

```
$ qtk test --timeout 5 --junit build-plain/junit.xml build-plain/gtest_ringbuf ../buggy/build/crashy build-plain/hang
PASS  gtest_ringbuf  [gtest]  4 tests, 0 failed, 0 skipped  (0.6s)
FAIL  crashy  [plain]  1 test, 1 failed, 0 skipped  (0.5s)
  x crashy.crashy: killed by SIGSEGV (exit code 139)
      Program terminated with signal SIGSEGV, Segmentation fault.
      #0  0x0000003c365e37cd in parse_header (packet=0x0) at crashy.c:8
      #1  0x0000003c365e37f2 in handle_packet (packet=0x0) at crashy.c:12
      #2  0x0000003c365e384e in main (argc=1, argv=0x4b12d13c58) at crashy.c:20
FAIL  hang  [plain]  1 test, 1 failed, 0 skipped  (5.4s)
  x hang.hang: timed out after 5s
FAILED: 6 tests, 2 failed, 0 skipped, in 3 binaries; JUnit report: build-plain/junit.xml
[exit 1]

$ qtk memcheck --fail-on-leak ../buggy/build/leaky
32 bytes in 1 block
  at make_label (examples/buggy/leaky.c:9)
  at main (examples/buggy/leaky.c:19)
1 leak, 32 bytes
[exit 1]

$ qtk sanitize ../buggy/build-san/overflow -- uaf
AddressSanitizer: heap-use-after-free
  at read_after_free (examples/buggy/overflow.c:19)
  at main (examples/buggy/overflow.c:37)
[exit 1]
```

(Paths shortened; program output and the `_start` frame left out.) The coverage part, with
gcovr's table borders trimmed:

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

Fuzzing `examples/fuzzme` for 30 seconds, and `qtk doctor` on the same target, run in a shell
where `$QTK_AFL_FUZZ` was not set, to show how a missing piece is reported:

```
$ qtk fuzz fuzzme --seeds seeds --time 30
copying afl-fuzz, the target and the seeds
fuzzing fuzzme for 30s
copying the results back
replaying 1 crash(es)
run_time 30, corpus_count 6, edges_found 11, saved_crashes 1

1 crash: AddressSanitizer: stack-buffer-overflow WRITE at parse (.../fuzzme.c:26)
  at libasan.so.8+0x2833d
  at parse (.../fuzzme.c:26)
  at ExecuteFilesOnyByOne (.../utils/aflpp_driver/aflpp_driver.c:300)
  ...
  e.g. fuzz-fuzzme/crashes/id_000000*
1 input timed out: fuzz-fuzzme/hangs

FAILED: 1 crash; results in fuzz-fuzzme
[exit 1]

$ qtk doctor
ok    target     vm (qnxvm)
ok    ssh        root@qnxvm:22 answers
ok    qnx        QNX 8.0.0 on X86_64
ok    memory     7911 MB free of 8191 MB
ok    disk       473 MB free in /tmp
ok    dumper     core files go to /data/var/dumper
ok    librcheck  /system/lib/librcheck.so
ok    gcov       .../ntox86_64-gcov
ok    gdb        .../ntox86_64-gdb
ok    addr2line  .../ntox86_64-addr2line
ok    libasan    .../target/qnx/x86_64/lib/libasan.so.8
WARN  afl-fuzz   $QTK_AFL_FUZZ is not set
                 fix: build afl-fuzz for QNX and point $QTK_AFL_FUZZ at it (or pass --afl-fuzz) (needed by qtk fuzz)

ready: 1 warning
[exit 0]
```

A deadlock, with [`examples/deadlock`](examples/deadlock) running on the same VM (a server
that sends to its own client while the client waits for its reply):

```
$ qtk ps --fail-on-deadlock deadlock_
deadlock_server (102834198/1) SEND: sending to deadlock_client (102850580)
deadlock_client (102850580/1) REPLY: waiting for a reply from deadlock_server (102834198)

DEADLOCK: deadlock_server (102834198/1) -> deadlock_client (102850580/1) -> deadlock_server (102834198/1)
  each waits on the next, and none of these processes has a thread left to answer
  (only a timeout or a signal can end it)
[exit 1]
```

The test suite has 20 end-to-end tests that run against the real target (`pytest -m e2e`):
exit codes and arguments, re-running a binary, a deliberate crash whose core lands in the bug
report, push/pull round trip, `ps`, the two deadlocks of `examples/deadlock`, live `logs -f` catching a freshly written slog2 entry, the
coverage gate above, `qtk test` with GoogleTest, Catch2, a crash and a hang (which must be gone
from `pidin` afterwards), bug report and `backtrace` symbolising a core, the librcheck leak,
three sanitizer findings and a clean run, reading the target's SSH banner through
`qtk forward`, `qtk doctor`, and `qtk fuzz` finding the overflow in `examples/fuzzme`. All figures here are about our own example code.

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

Layout: `transport.py` is the only module that calls `ssh`/`scp`; `device.py`, `coverage.py`,
`bugreport.py`, `testing.py`, `memcheck.py` and `sanitize.py` take a `Transport`, so unit tests
use a fake; `parsers.py` turns `pidin`, `slog2info`, librcheck and sanitizer output into data;
`junit.py` reads and writes JUnit XML; `cores.py` finds core dumps and runs gdb; `sdk.py` finds
SDK tools and libraries; `cli.py` is argument parsing only.

This project was built with Claude Code; the project instructions (`CLAUDE.md`, `GOAL.md`), the
QNX facts learned along the way (`.claude/skills/qnx-target/SKILL.md`), hooks and test skills are
in the repo.

## Licence

Apache-2.0. QNX SDP, its tools and VM images are not included and are not redistributed.
