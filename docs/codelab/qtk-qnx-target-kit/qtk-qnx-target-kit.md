id: qtk-qnx-target-kit
title: Run, Debug and Measure Code Coverage on a QNX Target with qtk
summary: Use qtk, a host-side command-line tool, to run programs on a QNX 8.0 target, read its logs and processes, collect a bug report, and measure the code coverage of your C code while it runs on QNX, with a threshold for CI.
categories: Developer Tools
tags: intermediate
platforms: QNX 8.0 on QEMU (x86_64)
published: 2026-12-09
status: published
authors: alanahmet
feedback_link: https://github.com/qnx/codelabs/issues

# Run, Debug and Measure Code Coverage on a QNX Target with qtk

## Overview
Duration: 2:00

When your code runs on a QNX target, the edit–run–debug loop usually means a handful of `scp`,
`ssh`, `pidin` and `slog2info` commands, and code coverage is hard to get at all: an instrumented
program tries to write its coverage files to paths that only exist on your build machine.

**qtk** (QNX Target Kit) is one host-side command that does this over SSH. In this codelab you
will use it on a QNX 8.0 target to:

- run a program on the target and get its exit code back,
- list processes and see which threads are blocked on which server (QNX message passing),
- write to and follow the QNX system log (slog2),
- collect a bug report that includes a core dump,
- measure the line coverage of a small C library **while it runs on QNX**, and fail a build when
  coverage drops below a threshold.

### What you'll need

- A Linux host or WSL 2 on Windows (Ubuntu 24.04 was used for this codelab).
- **QNX SDP 8.0** installed (free for non-commercial use), giving you `qcc` and `ntox86_64-gcov`.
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

```bash
source ~/qnx800/qnxsdp-env.sh
git clone <qtk repository URL> qtk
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

Other QNX codelabs in this repository show further ways to run QNX in QEMU.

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
Duration: 3:00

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

## Use it in CI
Duration: 2:00

On a CI runner that has the SDK and can reach a QNX target (for example a self-hosted runner next
to a QEMU VM or a board), the whole gate is a few lines:

```bash
source ~/qnx800/qnxsdp-env.sh
make -C examples/ringbuf COVERAGE=1
qtk cov run --reset examples/ringbuf/build/test_ringbuf
qtk cov report --build-dir examples/ringbuf/build --root examples/ringbuf \
    --exclude '.*test_.*' --fail-under 90 --cobertura coverage.xml
```

The step fails if any test fails (`qtk cov run` returns the program's exit code) or if coverage
drops below 90%. `coverage.xml` is Cobertura format, which most CI systems can display.

---

## Congratulations
Duration: 1:00

You ran programs on a QNX 8.0 target from your host, followed its system log, traced a
message-passing wait, captured a crash in a bug report, and measured the coverage of C code
running on QNX with a CI gate.

### What's next

- Point `qtk cov run` at your own project: add the two coverage flags and pass `--build-dir`.
- Run several test programs; their coverage adds up into one report.
- `scripts/demo.sh` in the repository runs this whole tour in one go.
