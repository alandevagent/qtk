# Demo video script — qtk (ends at 2:55, hard limit 3:00)

**Setup before recording**
- VM running: `scripts/qnxvm.sh start` (8 GB RAM; AddressSanitizer needs at least 3 GB).
- One WSL terminal at the repo root with `source ~/qnx800/qnxsdp-env.sh` already done.
- Font 18 pt or larger, dark theme, window about 110 × 30.
- Run `scripts/demo.sh` once beforehand: it builds `build-plain/` (tests, GoogleTest, slog_hello,
  hang), `build/` (coverage) and `../buggy/build*` (crash, leak, sanitizers). Then
  `cd examples/ringbuf`, where every command below runs.
- For the fuzzing segment: build `../fuzzme/fuzzme` as `examples/fuzzme/README.md` says, and
  `export QTK_AFL_FUZZ=<aflplusplus-qnx>/out/qnx-x86_64/target/bin/afl-fuzz`.
- Record with the Windows Snipping Tool (screen recording) or OBS.
- Commands are shown in `code`; what you say is in quotes. Cut the pauses while commands run.

Every number shown is about our own example code. Don't show or comment on QNX's own
performance.

---

### 0:00–0:14 — What it is, in plain words
**Screen:** the name, one sentence, and a picture: your PC, an arrow "over SSH", the QNX 8.0 device.
Then five real result lines (crash, use-after-free, deadlock, leak, coverage gate).

"qtk is one command on your PC that runs, tests and checks your programs on a QNX device. It finds
crashes, memory errors, deadlocks and leaks, and shows the file and line."

### 0:14–0:29 — The problem
**Screen:** the four tools, then the four checks (on Linux CI: yes; on the QNX target: no), then `qtk --help`.

"Today that means `scp`, `ssh`, `pidin` and `slog2info` by hand, and the checks CI runs on Linux are
hard to run on the target. qtk makes each one a single command."

The sections below follow; in the published video each starts about 14 seconds later than its heading says.

### 0:15–0:30 — Target and run
```
qtk target check
qtk run build-plain/test_ringbuf --quick ; echo "exit $?"
```
"qtk copies the binary to the QNX 8.0 target, runs it, and exits with the program's own exit
code, so it drops straight into scripts."

### 0:30–0:45 — QNX message passing
```
qtk ps --blocked
```
(with `examples/deadlock` started on the target beforehand)

"`--blocked` is QNX-specific: it turns SEND and REPLY states into who-is-waiting-on-whom. Here
a server sends to its own client, while that client waits for its reply. qtk follows the waits
and names the cycle: a deadlock."

### 0:45–1:20 — Coverage gate
```
qtk cov run --reset build/test_ringbuf --quick
qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90 ; echo "exit $?"
qtk cov run build/test_ringbuf
qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90 --html build/coverage
```
"Coverage on QNX: `qcc` rejects `--coverage`, and the program tries to write its data to my build
folder, which doesn't exist on the target. qtk points QNX's gcov runtime at `/tmp` and brings the
data home. Quick tests: 75%, the gate fails. Full suite: 96%, it passes."

### 1:20–1:50 — Tests, a crash, a hang
```
qtk test --timeout 5 --junit build-plain/junit.xml build-plain/gtest_ringbuf ../buggy/build/crashy build-plain/hang
```
"`qtk test` runs GoogleTest, Catch2, CppUTest or plain programs on the target and writes one JUnit
report. This one crashed: qtk ran the SDK's gdb on the core QNX's dumper wrote, and the failure
says `parse_header` at `crashy.c` line 8. This one hung, was stopped after five seconds, and the
rest still ran."

### 1:50–2:05 — Leaks with librcheck
```
qtk memcheck --fail-on-leak ../buggy/build/leaky
```
"QNX ships a leak checker, librcheck, whose trace is meant to be read in the IDE. `qtk memcheck`
runs it from the command line and reads the trace: 32 bytes leaked, allocated in `make_label`, `leaky.c` line 9."

### 2:05–2:20 — AddressSanitizer on QNX
```
qtk sanitize ../buggy/build-san/overflow -- uaf
```
"ASan on QNX needs runtimes the target doesn't have, ASLR off and 3 GB of RAM. qtk handles all
three: here's a use-after-free, with its source line."

### 2:20–2:40 — Fuzzing on the target
```
qtk fuzz ../fuzzme/fuzzme --seeds ../fuzzme/seeds --time 30 ; echo "exit $?"
```
**Screen:** only qtk's own summary at the end (never AFL++'s status screen).

"`qtk fuzz` runs AFL++, ported to QNX, on the target itself, then replays each crash for a
stack: a stack-buffer-overflow in `parse`, `fuzzme.c` line 26, and exit 1 for CI."

### 2:40–2:55 — Setup check, close
```
qtk doctor
```
**Screen:** the doctor table, then the README "Why this is QNX-specific".

"`qtk doctor` checks the target and the SDK pieces each command needs and says how to fix what's
missing. Every check here can run in CI: one script writes JUnit and Cobertura reports. qtk is open source under
Apache-2.0, tested end to end against a real QNX 8.0 target, with a codelab. Links are in the
description."

---

**YouTube description:** one line from the elevator pitch, then the repo URL and the codelab link.
Visibility: **Public** (the rules require the video to be publicly visible on YouTube). Under
three minutes, in English, no music and no third-party trademarks or logos (show the
README in the editor or terminal, not in a browser).
