id: qtk-qnx-target-kit
title: Run, Test, Debug and Measure Your Code on a QNX Target with qtk
summary: Use qtk, a host-side command-line tool, to run programs on a QNX 8.0 target, read its logs and processes, collect a bug report, and gate your C/C++ code in CI while it runs on QNX: unit tests with JUnit output and crash backtraces, code coverage, memory leaks with librcheck, and AddressSanitizer.
categories: Developer Tools
tags: intermediate
platforms: QNX 8.0 on QEMU (x86_64)
published: 2026-12-09
status: published
authors: alanahmet
feedback_link: https://github.com/qnx/codelabs/issues

# Run, Test, Debug and Measure Your Code on a QNX Target with qtk

## Overview
Duration: 2:00

When your code runs on a QNX target, the edit–run–debug loop usually means a handful of `scp`,
`ssh`, `pidin` and `slog2info` commands, and code coverage is hard to get at all: an instrumented
program tries to write its coverage files to paths that only exist on your build machine.

**qtk** (QNX Target Kit) is one host-side command that does this over SSH. In this codelab you
will use it on a QNX 8.0 target to:

- run a program on the target and get its exit code back,
- list processes, see which threads are blocked on which server (QNX message passing), and
  find deadlocks,
- write to and follow the QNX system log (slog2),
- collect a bug report that includes a core dump,
- measure the line coverage of a small C library **while it runs on QNX**, and fail a build when
  coverage drops below a threshold,
- run unit tests on the target with a JUnit report, and get a backtrace when one crashes,
- find memory leaks with QNX's own librcheck, and memory errors with AddressSanitizer.

### What you'll need

- A Linux host or WSL 2 on Windows (Ubuntu 24.04 was used for this codelab).
- **QNX SDP 8.0** installed (free for non-commercial use), giving you `qcc`, `ntox86_64-gcov`,
  `ntox86_64-gdb` and `ntox86_64-addr2line`.
- A **QNX 8.0 target** you can reach with key-based SSH as `root`. This codelab used an x86_64
  QEMU image built with `mkqnximage`; the next step shows one way to get one.
- Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/) (or pip).

---

## Get a QNX target
Duration: 6:00

If you already have a QNX 8.0 target with SSH access, skip to the next step.

The qtk repository includes `scripts/qnxvm.sh`, which uses the SDK's `mkqnximage` to build a
headless x86_64 image, boots it in QEMU (with KVM) as a systemd service, and adds an SSH alias
called `qnxvm`. It expects libvirt's `default` network (bridge `virbr0`) to be available.
The VM gets 8 GB of RAM (`QNX_VM_RAM` changes it); AddressSanitizer, used near the end of
this codelab, needs at least 3 GB on QNX.

```bash
source ~/qnx800/qnxsdp-env.sh
git clone https://github.com/alandevagent/qtk.git qtk
cd qtk
scripts/qnxvm.sh start
```

When it finishes it prints the VM's address:

```text
QNX VM up at 192.168.122.242 (ssh qnxvm)
```

Check that SSH works:

```bash
ssh qnxvm uname -a
```

```text
QNX qnxvm 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64
```

The QNX codelabs at https://github.com/qnx/codelabs show further ways to run QNX in QEMU.

---

## Install qtk and add your target
Duration: 3:00

From the qtk folder:

```bash
uv tool install .
qtk --version
```

Tell qtk about your target. Any host name or SSH alias works; `--default` makes it the target
used when you don't pass `-t`:

```bash
qtk target add vm qnxvm --default
qtk target check
```

```text
QNX qnxvm 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64
```

Every qtk command also accepts `--json` for scripts and CI.

---

## Run a program on the target
Duration: 4:00

The repository's `examples/ringbuf` is a small ring-buffer library in C with a test program.
Build it with `qcc` and run the test on QNX:

```bash
source ~/qnx800/qnxsdp-env.sh
cd examples/ringbuf
make BUILD=build-plain
qtk run build-plain/test_ringbuf --quick
```

```text
13 checks, 0 failed (quick)
```

`qtk run` copied the binary to `/tmp/qtk` on the target, ran it with your arguments, removed it,
and exited with **the program's own exit code**, so it works in scripts:

```bash
qtk run build-plain/test_ringbuf --quick && echo "tests passed on QNX"
```

qtk's own options (`-e NAME=VALUE`, `--cwd`, `--timeout`, `--keep`) go before the binary;
everything after the binary goes to the program.

---

## See processes and who is blocked on whom
Duration: 5:00

`qtk ps` reads `pidin` and groups threads into processes. Give it part of a name to filter:

```bash
qtk ps sshd
```

```text
     PID     PPID   UID  THR  STATES                       PATH
  249870        1     0    1  SIGWAITINFO                  /system/bin/sshd
19890178   249870     0    1  SIGWAITINFO                  /system/bin/sshd-session
```

In QNX, a client that sends a message is blocked until the server replies. `--blocked` lists
those waits with the server's name, which is often the quickest way to see why something hangs:

```bash
qtk ps --blocked
```

```text
ksh (57351/1) REPLY: waiting for a reply from devc-ser8250 (49157)
```

`--blocked` also follows those waits and reports the ones that can never end. The repository
has a pair of programs that deadlock on purpose: the client sends a request and waits for the
reply, and the server, before replying, sends a message back to that client. Build them, start
them on the target (they end by themselves after 60 seconds) and look again:

```bash
make -C examples/deadlock
qtk shell "mkdir -p /tmp/dl"
qtk push examples/deadlock/build/deadlock_server /tmp/dl/deadlock_server
qtk push examples/deadlock/build/deadlock_client /tmp/dl/deadlock_client
qtk shell "(/tmp/dl/deadlock_server /tmp/dl/deadlock_client 60 >/dev/null 2>&1 &)"
qtk ps --fail-on-deadlock deadlock_
```

```text
deadlock_server (102834198/1) SEND: sending to deadlock_client (102850580)
deadlock_client (102850580/1) REPLY: waiting for a reply from deadlock_server (102834198)

DEADLOCK: deadlock_server (102834198/1) -> deadlock_client (102850580/1) -> deadlock_server (102834198/1)
  each waits on the next, and none of these processes has a thread left to answer
  (only a timeout or a signal can end it)
```

The command exits 1, so a CI job can tell a deadlock from a slow test. qtk needs nothing added
to the programs: `pidin` shows, for every blocked thread, the process it waits on (SEND and
REPLY) or the thread that holds the mutex it wants (MUTEX), and qtk follows those waits.
`examples/deadlock/mutex_abba.c` is the mutex case. When a process in a cycle still has other
threads, qtk reports a send cycle (a possible deadlock) instead, because `pidin` does not say
which thread owes the reply.

Use `qtk ps --threads` for one row per thread, and `--json` for the full data.

---

## Write to and follow the system log
Duration: 5:00

QNX programs log through slog2. Here is a tiny program that writes one WARNING entry (it is
`tests/e2e/c/slog_hello.c` in the repository):

```c
#include <stdio.h>
#include <sys/slog2.h>
#include <unistd.h>

int main(int argc, char **argv) {
    slog2_buffer_set_config_t config = {0};
    slog2_buffer_t buffer;

    config.num_buffers = 1;
    config.buffer_set_name = "qtk_test";
    config.verbosity_level = SLOG2_DEBUG2;
    config.buffer_config[0].buffer_name = "main";
    config.buffer_config[0].num_pages = 1;
    if (slog2_register(&config, &buffer, 0) == -1) {
        perror("slog2_register");
        return 1;
    }
    slog2f(buffer, 0, SLOG2_WARNING, "%s", argc > 1 ? argv[1] : "hello from qtk");
    sleep(1);
    return 0;
}
```

Build it, then open a second terminal and follow the log there:

```bash
qcc -Vgcc_ntox86_64 -o build-plain/slog_hello ../../tests/e2e/c/slog_hello.c -lslog2
```

```bash
# second terminal
qtk logs -f --buffer qtk_test
```

Back in the first terminal, run the program:

```bash
qtk run build-plain/slog_hello "hello from the codelab"
```

The entry appears in the second terminal as it is written:

```text
Dec 09 14:22:09.515 WARN qtk_test[20099095] main: hello from the codelab
```

Stop following with Ctrl+C. Without `-f`, `qtk logs` prints what is already in the log. Filter
by severity (`-l warning`), regex (`-g`), process id (`-p`) or buffer set (`-b`), keep the last
entries with `-n 20`, or use `--json`.

---

## Collect a bug report with a core dump
Duration: 4:00

Make a program that crashes:

```bash
cat > crash.c <<'EOF'
#include <stdio.h>
int main(void) { volatile int *p = 0; puts("about to crash"); fflush(stdout); return *p; }
EOF
qcc -Vgcc_ntox86_64 -g -o build-plain/crashy crash.c
qtk run build-plain/crashy
echo "exit code: $?"
```

```text
about to crash
Memory fault (core dumped)
exit code: 139
```

QNX's `dumper` wrote a core file on the target. `qtk bugreport` finds out where by reading
dumper's own command line, and puts the core into a zip with the process list, the system log
and system information:

```bash
qtk bugreport -o report.zip
unzip -l report.zip
```

The zip contains `system/`, `processes/` (raw `pidin` output plus `processes.json`), `logs/`
(raw `slog2info` plus `slog2info.json`), `cores/crashy.core` and a `manifest.json`. Use
`--no-cores` to leave core files out, or `--max-core-mb` to limit their size.

Give it the binary that crashed (built with `-g`) and the zip also gets a readable stack,
`cores/crashy.core.backtrace.txt`, made on your host by the SDK's `ntox86_64-gdb`:

```bash
qtk bugreport -o report.zip --binary build-plain/crashy
```

`--symbols DIR` does the same for every binary in a folder, and `qtk backtrace CORE BINARY` reads
a single core you already have.

---

## Build with coverage
Duration: 3:00

gcc's `--coverage` switch is not accepted by `qcc`. Use the two flags it stands for:

- compile with `-fprofile-arcs -ftest-coverage`,
- link with `-fprofile-arcs`.

The example's Makefile does this when you pass `COVERAGE=1`:

```bash
make COVERAGE=1
ls build
```

```text
ringbuf.gcno  ringbuf.o  test_ringbuf  test_ringbuf.gcno  test_ringbuf.o
```

Each `.gcno` file describes one object. When the program runs it writes counts to a matching
`.gcda` file, at the absolute path of your **build machine's** build folder. If you just
`qtk run` the program, QNX has no such folder and prints:

```text
profiling:/mnt:Cannot create directory
```

---

## Collect coverage on the target
Duration: 4:00

`qtk cov run` solves this. It reads the `.gcda` paths out of the binary, matches them to the
`.gcno` files in your build folder, and runs the program with `GCOV_PREFIX` and
`GCOV_PREFIX_STRIP` set so QNX writes the files under `/tmp/qtk` instead. Then it copies them
back next to the `.gcno` files:

```bash
qtk cov run --reset build/test_ringbuf --quick
```

```text
13 checks, 0 failed (quick)
qtk: coverage: 2 .gcda file(s) updated in build
```

Runs add up: before running, qtk copies the counts you already have to the target, and QNX's
coverage runtime adds the new run to them. `--reset` starts from zero. If you rebuild, data from
the old build is dropped rather than mixed in.

---

## Report coverage and gate a build
Duration: 4:00

`qtk cov report` runs gcovr with the SDK's `ntox86_64-gcov`. Leave the test program itself out of
the numbers and ask for at least 90% line coverage:

```bash
qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90
echo "exit code: $?"
```

```text
File                                         Lines     Exec  Cover   Missing
ringbuf.c                                       64       48    75%   12,31,54,79-81,83-85,87-93
TOTAL                                           64       48    75%
qtk: error: line coverage 75.0% is below --fail-under 90%
exit code: 1
```

The quick test subset skips the wrap-around and resize tests, and the gate catches it. Run the
full suite; its counts are added to the quick run's:

```bash
qtk cov run build/test_ringbuf
qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90 --html build/coverage
```

```text
ringbuf.c                                       64       62    96%   12,85
TOTAL                                           64       62    96%
HTML report: build/coverage/index.html
```

Open `build/coverage/index.html` to see each line of `ringbuf.c` marked as run or not run.

---

## Run unit tests on the target
Duration: 5:00

`qtk test` copies each test binary to the target, runs it there with a time limit enforced by the
target itself, and collects the results into one JUnit XML report that CI systems can show.
It recognises GoogleTest, Catch2 and CppUTest programs and asks them for their own JUnit report;
any other program counts as one test that passes when it exits 0.

The repository has a GoogleTest version of the ring buffer tests. GoogleTest is not part of the
SDK, so fetch and build it for QNX first (no cmake needed), then build the tests:

```bash
bash scripts/fetch-test-frameworks.sh          # pinned GoogleTest + Catch2 into ~/.cache/qtk
make -C examples/ringbuf BUILD=build-plain GTEST=1
```

On QNX, GoogleTest programs need `-lregex` (the POSIX regex functions live in their own library);
the Makefile adds it. Now add two programs that go wrong: `examples/buggy/crashy` dereferences
a NULL pointer two calls deep, and `hang` never ends.

```bash
make -C examples/buggy
qcc -Vgcc_ntox86_64 -g -o examples/ringbuf/build-plain/hang tests/e2e/c/hang.c
cd examples/ringbuf
qtk test --timeout 5 --junit build-plain/junit.xml build-plain/gtest_ringbuf ../buggy/build/crashy build-plain/hang
```

```text
PASS  gtest_ringbuf  [gtest]  4 tests, 0 failed, 0 skipped  (0.6s)
FAIL  crashy  [plain]  1 test, 1 failed, 0 skipped  (0.5s)
  x crashy.crashy: killed by SIGSEGV (exit code 139)
      Program terminated with signal SIGSEGV, Segmentation fault.
      #0  0x0000003c365e37cd in parse_header (packet=0x0) at crashy.c:8
      #1  0x0000003c365e37f2 in handle_packet (packet=0x0) at crashy.c:12
      #2  0x0000003c365e384e in main (argc=1, argv=0x4b12d13c58) at crashy.c:20

      handling packet
FAIL  hang  [plain]  1 test, 1 failed, 0 skipped  (5.4s)
  x hang.hang: timed out after 5s
      hanging

FAILED: 6 tests, 2 failed, 0 skipped, in 3 binaries; JUnit report: build-plain/junit.xml
```

A few things happened on the target:

- the crash made QNX's `dumper` write a core; qtk fetched that core, ran the SDK's gdb on it on
  your host, and put the stack into the failure, so the report says *where* it crashed;
- `hang` was stopped by the target's `timeout` after 5 seconds (it is gone from `qtk ps`), and
  the next binary still ran;
- the command exited with 1, which fails a CI step.

Arguments after `--` go to every test binary, e.g. `-- --gtest_filter='RingBuf.*'`.

---

## Find memory leaks with librcheck
Duration: 4:00

QNX ships a memory-analysis library, `librcheck`, which the Momentics IDE uses. `qtk memcheck`
uses it from the command line: it preloads the library, collects its report, groups the leaks by
where they were allocated and turns the addresses into functions and lines with the SDK's
`addr2line`. `examples/buggy/leaky` forgets to free one label:

```bash
qtk memcheck --fail-on-leak ../buggy/build/leaky
```

```text
sensor-0
sensor-1
sensor-2

== librcheck: leaky exited with 0
32 bytes in 1 block
  at make_label (examples/buggy/leaky.c:9)
  at main (examples/buggy/leaky.c:19)
  at _start (/builds/workspace/qnxos_be-800/code/lib/c/startup/x86_64/crt1.S:92)
1 leak, 32 bytes
```

(Your paths will be absolute.) With `--fail-on-leak` the command exits 1, so a leak fails the
build. The ring buffer tests are clean:

```bash
qtk memcheck --fail-on-leak build-plain/test_ringbuf
```

```text
32 checks, 0 failed

== librcheck: test_ringbuf exited with 0
no leaks
```

---

## Catch memory errors with AddressSanitizer
Duration: 4:00

GCC's AddressSanitizer and UndefinedBehaviorSanitizer work on QNX 8.0, with three catches that
`qtk sanitize` takes care of: the runtime libraries come with the SDK but not with the target
(qtk copies them over once), ASan refuses to start while address space layout randomisation is
on (qtk runs the program under `on -ad`), and ASan needs a target with at least 3 GB of RAM.

Build with the sanitizers. `qcc` does not add their libraries by itself, so link them:

```bash
make -C ../buggy SAN=1        # -fsanitize=address,undefined, linked with -lasan -lubsan
qtk sanitize ../buggy/build-san/overflow -- uaf
```

```text
AddressSanitizer: heap-use-after-free
  at read_after_free (examples/buggy/overflow.c:19)
  at main (examples/buggy/overflow.c:37)
  at _start (/builds/workspace/qnxos_be-800/code/lib/c/startup/x86_64/crt1.S:90)

1 finding; full reports with --json or --junit
```

UBSan findings fail the gate too, even though the program carries on and exits 0:

```bash
qtk sanitize ../buggy/build-san/overflow -- signed
```

```text
-2147483648
done

UndefinedBehaviorSanitizer: signed integer overflow: 2147483647 + 1 cannot be represented in type 'int' at overflow.c:30:18
  at add_one (examples/buggy/overflow.c:30)
  at main (examples/buggy/overflow.c:41)
  at _start (/builds/workspace/qnxos_be-800/code/lib/c/startup/x86_64/crt1.S:90)

1 finding; full reports with --json or --junit
```

---

## Use it in CI
Duration: 2:00

On a CI runner that has the SDK and can reach a QNX target (for example a self-hosted runner next
to a QEMU VM or a board), the coverage gate is a few lines:

```bash
source ~/qnx800/qnxsdp-env.sh
make -C examples/ringbuf COVERAGE=1
qtk cov run --reset examples/ringbuf/build/test_ringbuf
qtk cov report --build-dir examples/ringbuf/build --root examples/ringbuf \
    --exclude '.*test_.*' --fail-under 90 --cobertura coverage.xml
```

The step fails if any test fails (`qtk cov run` returns the program's exit code) or if coverage
drops below 90%. `coverage.xml` is Cobertura format, which most CI systems can display.

`scripts/ci-gate.sh` in the repository runs all four gates (tests, coverage, leaks, sanitizers),
keeps going when one fails so you get every report, and exits 1 if any failed:

```bash
OUT=reports FAIL_UNDER=90 bash scripts/ci-gate.sh
```

```text
| gate | result |
|---|---|
| tests | pass |
| coverage | pass |
| leaks | pass |
| sanitizers | pass |
all gates passed; reports in reports
```

`.github/workflows/qnx-gate.yml` runs the same script on a self-hosted GitHub Actions runner.

---

## Congratulations
Duration: 1:00

You ran programs on a QNX 8.0 target from your host, followed its system log, traced a
message-passing wait, captured a crash in a bug report, and gated C/C++ code running on QNX on
its tests, coverage, leaks and memory errors.

### What's next

- Point `qtk cov run` at your own project: add the two coverage flags and pass `--build-dir`.
- Run several test programs; their coverage adds up into one report.
- `scripts/demo.sh` in the repository runs this whole tour in one go.
- `qtk forward 8080 80` makes a port on the target reachable from your host (and `qtk reverse`
  the other way), for a debug server or a web UI.
