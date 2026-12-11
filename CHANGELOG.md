# Changelog

All notable changes to qtk. The format follows [Keep a Changelog](https://keepachangelog.com/),
and the project uses [Semantic Versioning](https://semver.org/).

## 0.3.0 - 2026-12-10

Fuzzing on the target, and a setup check. Checked against QNX 8.0.0 x86_64 in QEMU.

### Added
- `qtk fuzz`: run AFL++ built for QNX ([aflplusplus-qnx](https://github.com/alandevagent/aflplusplus-qnx))
  on the target for `--time` seconds, copy the crashes, hangs, corpus and `fuzzer_stats` back
  (`:` in AFL++'s file names becomes `_`, so they can exist on Windows), replay each crash under
  ASan and group the crashes by kind and source line. Exit 1 on any crash; `--junit` writes one
  failure per crash site. A session whose fork server is lost in its first second, which
  happened now and then with ASan builds in our setup, is started again.
- `qtk doctor`: checks SSH, the QNX release, free memory for ASan, space in `/tmp`, `dumper`,
  `librcheck`, and the SDK tools and `libasan` for the target's CPU; prints each fix and the
  commands it affects.
- `examples/fuzzme`: a parser with a planted stack overflow for trying `qtk fuzz`.

### Fixed
- `qtk sanitize` (and `qtk fuzz`): frames after the first are return addresses and are now
  looked up one byte earlier, so they name the line of the call instead of the next one.

### Changed
- `scripts/qnxvm.sh` builds new VMs with 8 GB of RAM (fuzzing with AddressSanitizer keeps two
  ASan processes alive).

## 0.2.0 - 2026-12-09

Quality gates for code running on QNX. Every feature below was checked against QNX 8.0.0 x86_64
in QEMU first, and the facts it relies on are recorded in `.claude/skills/qnx-target/SKILL.md`.

### Added
- `qtk test`: run test binaries on the target with an on-target timeout; read GoogleTest,
  Catch2 and CppUTest JUnit reports (or use exit codes); attach a gdb backtrace when a test
  binary crashes; one merged JUnit report with `--junit`; exit 1 on any failure.
- `qtk memcheck`: run a program under QNX's librcheck and report leaks grouped by allocating
  stack, resolved to function and file:line; `--fail-on-leak` and `--junit` for CI.
- `qtk sanitize`: run an ASan/UBSan build on the target (runtimes copied from the SDK, ASLR
  off via `on -ad`) and report findings with source lines.
- `qtk backtrace CORE BINARY`, and `qtk bugreport --binary/--symbols`, which adds a
  `.backtrace.txt` next to each core.
- `qtk forward` / `qtk reverse`: ssh -L / -R tunnels in the foreground.
- `scripts/ci-gate.sh` (tests, coverage, leaks, sanitizers in one gate) and the
  `.github/workflows/qnx-gate.yml` workflow for a self-hosted runner.
- `scripts/fetch-test-frameworks.sh`: pinned GoogleTest, Catch2 and CppUTest; GoogleTest built
  with q++, CppUTest with cmake and qcc.
- CppUTest: tests that ran but are missing from CppUTest's JUnit files (a group that runs in
  two parts) are found with `-ln` and reported, so the counts match CppUTest's own.
- `examples/buggy` (a crash, a leak, memory errors); `examples/ringbuf` gains GoogleTest
  (`make GTEST=1`) and sanitizer (`make SAN=1`) builds.
- README: how to use `qtk run` as a cargo runner for Rust (not verified with a Rust toolchain).

### Changed
- `scripts/qnxvm.sh` builds new VMs with 4 GB of RAM (AddressSanitizer needs at least 3 GB).

### Security
- JUnit reports and tool output from the target are size-capped; XML with a DOCTYPE or ENTITY
  is refused, and reports are rebuilt rather than passed through.
- gdb reads cores with `-nx` and auto-load off; forwarded hosts and ports are validated so they
  can never become ssh options.

## 0.1.0 - 2026-12-09

First release, for the QNX Global Hackathon (Developer Tooling & Host Tools).
Verified against QNX 8.0.0 x86_64 in QEMU, built with QNX SDP 8.0 (`qcc -Vgcc_ntox86_64`).

### Added
- `qtk target add/list/use/remove/check`: QNX targets reachable over SSH, stored in TOML.
- `qtk shell`, `qtk push`, `qtk pull`: shell and file copy over the system's OpenSSH.
- `qtk run`: copy a binary to the target, run it with arguments, environment and working
  directory, and exit with the program's own exit code.
- `qtk ps`: processes and threads from `pidin`; `--threads`; `--blocked` shows which thread
  waits on which server (QNX message passing).
- `qtk logs`: the slog2 system log, filtered by severity, regex, buffer set and process id,
  with `--tail` and live `--follow`.
- `qtk bugreport`: system information, processes, logs and `dumper` core files in one zip.
- `qtk cov run` / `qtk cov report` / `qtk cov reset`: code coverage of programs running on the
  target, reported with gcovr and the SDK's `ntox86_64-gcov` as text, HTML, Cobertura or JSON,
  with `--fail-under` as a CI gate.
- `--json` on every command.
- `examples/ringbuf`: a small C library and test used to demonstrate coverage.
- `scripts/qnxvm.sh`: build and run a headless QNX 8.0 QEMU VM from WSL or Linux;
  `scripts/demo.sh`: the whole tour against a target.
- README, a codelab in the qnx/codelabs format, unit tests on Windows and Linux in CI,
  and end-to-end tests against a real QNX target.

### Security
- Core file names from the target are only copied when they are plain names.
- Target host and user names that ssh would read as options are refused.

