# Devpost submission draft — qtk (QNX Target Kit)

Paste each section into the matching Devpost field. Replace `VIDEO_URL` once the video is uploaded. The repository addresses
assume the GitHub repositories are created as `alandevagent/qtk` and `alandevagent/aflplusplus-qnx`.

---

## Project name
qtk — QNX Target Kit

## Elevator pitch (one line, ≤ 200 characters)
adb-style host CLI for QNX 8.0, plus CI gates for code running on the target: tests with
crash backtraces, coverage, librcheck leaks, AddressSanitizer and AFL++ fuzzing.

## Category
Developer Tooling & Host Tools

## About the project

### Inspiration
Working on a QNX target from a laptop means a lot of separate `scp`, `ssh`, `pidin` and
`slog2info` commands. Android developers get all of that from one tool, `adb`. And
the quality checks a C/C++ team runs in CI (unit tests, coverage, leak checks, sanitizers) are
hard to run where the code really runs: a `--coverage` build tries to write its data to the
build machine's folders, QNX's leak checker `librcheck` writes a trace that its docs say only
the IDE can practically display, and AddressSanitizer needs ASLR off and runtimes the target
doesn't ship.

### What it does
qtk is a single command-line tool on your host that talks to a QNX 8.0 target over SSH:

- `qtk run ./test --quick`: copies the binary, runs it on QNX, and exits with **its** exit
  code, so it drops into scripts and CI.
- `qtk ps --blocked`: turns `pidin` thread states into "who is waiting on whom", for example
  `ksh (57351/1) REPLY: waiting for a reply from devc-ser8250`. It shows QNX message passing
  at a glance.
- `qtk logs -f -l warning`: the slog2 system log, parsed, filtered, colour-coded and followed
  live.
- `qtk bugreport`: finds where `dumper` writes core files and zips them with the process list,
  the log and system information.
- `qtk cov run` + `qtk cov report --fail-under 90`: runs a coverage-instrumented test on QNX,
  brings the coverage data home, and produces a gcovr report (text, HTML, Cobertura) with the
  SDK's `ntox86_64-gcov`. It exits 1 when coverage drops below the threshold.
- `qtk test`: runs test binaries on the target under the target's own `timeout`, reads
  GoogleTest/Catch2/CppUTest results, and merges them into one JUnit report. When a test
  crashes, it fetches the fresh core and attaches the SDK gdb's backtrace to the failure
  (`parse_header (packet=0x0) at crashy.c:8`).
- `qtk memcheck --fail-on-leak`: runs a program under QNX's `librcheck` and reports each leak
  with its allocation stack resolved to source lines (`make_label (leaky.c:9)`).
- `qtk sanitize`: runs an ASan/UBSan build on QNX (runtimes copied over, `on -ad` for ASLR)
  and reports findings with source lines.
- `qtk fuzz`: runs AFL++ ported to QNX (our other entry) on the target for a set time,
  brings the crashes home, replays each under ASan and groups them by source line
  (`stack-buffer-overflow WRITE at parse (fuzzme.c:26)`); exit 1 and JUnit for CI.
- `qtk doctor`: checks SSH, the QNX release, free memory for ASan, `/tmp` space, `dumper`,
  `librcheck` and the SDK tools for the target's CPU, and says how to fix each gap and which
  commands it affects.
- `qtk backtrace`, `qtk bugreport --symbols`: readable stacks for core dumps.
- `qtk forward` / `qtk reverse`: port tunnels, like `adb forward`.
- `scripts/ci-gate.sh` and a GitHub Actions workflow for a self-hosted runner: the four
  original gates,
  with JUnit, Cobertura and HTML reports.

Every command has `--json` output, and every gate exits 1 when it fails.

### Where the QNX-specific parts are (for judges)
- `src/qtk/coverage.py`: on-target coverage. It reads the `.gcda` paths embedded in the binary,
  works out `GCOV_PREFIX`/`GCOV_PREFIX_STRIP` so QNX's gcov runtime writes under `/tmp`,
  uploads earlier counts so runs add up on the target, drops data from older builds, and
  copies the results back.
- `src/qtk/testing.py`, `src/qtk/cores.py`: tests run under the target's `timeout`; fresh cores
  found with whole-second file times in mind; backtraces with `ntox86_64-gdb`.
- `src/qtk/memcheck.py`: a command-line front end for QNX's `librcheck`: it parses the trace
  that QNX's docs say is too cryptic to read by hand (format captured from real runs).
- `src/qtk/sanitize.py`: ASan/UBSan on QNX: SDK runtimes pushed, `on -ad`, 3 GB RAM check.
- `src/qtk/fuzz.py`: AFL++ on the target: `on -ad` for ASan builds, crash files renamed
  (`:` cannot exist on Windows), replays without core dumps (ASan processes are about 1.8 GB
  in our setup), and a restart when the fork server is lost in the first second.
- `src/qtk/doctor.py`: reads `pidin info`, `df -k` (no header on QNX), `dumper`'s command line
  and the target's library path (`getconf _CS_LIBPATH`).
- `src/qtk/parsers.py`: parsers for `pidin -F`, `slog2info` (including live-mode markers and
  multi-buffer sets), librcheck and sanitizer reports, tested against output captured from a
  real QNX 8.0 target (`tests/fixtures/`).
- `src/qtk/device.py`, `src/qtk/bugreport.py`: QNX behaviours found on the real target, such as
  a recently run binary that can't be overwritten, `dumper`'s core directory, and ISO dates in
  QNX's `ls`.
- `examples/ringbuf` (coverage, GoogleTest), `examples/buggy` (crash, leak, memory errors) and
  `examples/fuzzme` (a planted overflow for `qtk fuzz`), built with `qcc`/`q++`.
- `tests/e2e/`: 19 end-to-end tests that run against a real QNX 8.0 VM.
- `.claude/skills/qnx-target/SKILL.md`: every QNX fact qtk relies on, as verified on the VM.

### How it meets the judging criteria
- **Technological Implementation:** every command runs against a real QNX 8.0 target. There
  are 19 end-to-end tests on the target, 177 unit tests and `mypy --strict`, and the parsers
  are tested against output captured from the target.
- **Design:** one tool with one shape. Every command has `--json`; every gate exits 1 when it
  fails and writes JUnit, Cobertura or HTML; `qtk doctor` says what is missing and how to fix
  it; a codelab walks through all of it.
- **Potential Impact:** teams building for QNX can run in CI, on the target, the checks they
  already run on the host: tests, coverage, leak checks, sanitizers and fuzzing.
- **Innovation & AI Creativity:** `qtk ps --blocked` turns thread states into who is waiting
  on whom in QNX message passing, and coverage data is redirected and added up on the target
  with paths read from the binary. qtk was built with an AI agent under the rule that every
  QNX fact is checked on the target first (see "How we built it").

Bonus prize this entry is put forward for: **Best Codelab/Tutorial** (address under Links).

### How we built it
- **Language and dependencies:** Python 3.11+, standard library only, plus gcovr. qtk drives
  the system's OpenSSH, so it runs on Windows, Linux and macOS hosts.
- **Test target:** QNX SDP 8.0 on Ubuntu 24.04 under WSL 2, with a QNX 8.0 x86_64 image from
  `mkqnximage` running in QEMU/KVM. The repo's `scripts/qnxvm.sh` builds and starts it.
- **Facts from the device, not assumptions.** Every QNX behaviour qtk relies on was checked on
  that target first and recorded:
  - `qcc` rejects `--coverage`, so builds use `-fprofile-arcs -ftest-coverage`;
  - `.gcda` files merge across runs;
  - `slog2info -w` prints marker lines;
  - the `dumper` core directory is read from its own command line;
  - GoogleTest on QNX needs `-lregex`; the SDK's archiver is `x86_64-pc-nto-qnx8.0.0-ar`;
  - `librcheck` only records leak stacks with `MALLOC_START_TRACING=1`;
  - ASan needs ASLR off (`on -ad`) and at least 3 GB of RAM; qcc doesn't add `-lasan -lubsan`;
  - `test -nt` compares whole seconds.
- **Engineering:** mypy --strict and ruff; 177 unit tests with a fake transport; a CI
  workflow for Windows and Linux; code review and security review before release. Output from the target
  is treated as untrusted (size caps, no XML DOCTYPEs, gdb with auto-load off).
- **Built with Claude Code:**
  - project instructions (`CLAUDE.md`, `GOAL.md`);
  - a skill holding the verified QNX facts (`.claude/skills/qnx-target`);
  - hooks that format on edit and run the tests at the end of each turn;
  - an end-to-end test skill.

### Challenges we ran into
- **Coverage paths.** The instrumented program wants to write to a path like
  `/mnt/d/Projects/.../build/ringbuf.gcda` on the target. qtk reads those paths out of the
  binary, matches them against the `.gcno` files, and computes how many leading path parts
  to strip.
- **Rebuilds.** Coverage data from an older build must not be merged into a new build's
  counts, so qtk drops it.
- **A missing backtrace.** The end-to-end test found crashes whose core "wasn't new": QNX's
  `test -nt` compares whole seconds, and a fast crash lands in the same second as the run's
  stamp file. qtk now asks "not older than the stamp" instead.
- **A hang that outlived its timeout.** Killing `ssh` on the host leaves the program running on
  QNX, so tests are wrapped in the target's own `timeout` and checked to be gone from `pidin`.
- **An exclusion pattern that silently failed.** Following our own codelab exposed that
  gcovr's `--exclude` matches paths from the current folder, so `test_.*` silently included
  the test file when run from the repo root.

### Accomplishments that we're proud of
- The coverage gate works end to end on real QNX. The quick test subset reaches 75% line
  coverage and the gate fails. The full suite, accumulated on the target, reaches 96% and passes.
- Four gates on real QNX in one command: a crash reported with its source line, a leak with
  its allocation stack, a use-after-free and a signed overflow with theirs.
- Fuzzing as a fifth gate: `qtk fuzz` finds the planted overflow in `examples/fuzzme` within
  a minute and reports it at `fuzzme.c:26`, ready for JUnit.
- A codelab in the qnx/codelabs format that we followed step by step on a fresh setup.

### What we learned
How QNX's gcov runtime, `pidin` thread states, slog2 buffer sets, `dumper`, `librcheck` and the
GCC sanitizers behave in practice, and how to drive them from a host tool.

### What's next for qtk
- Verify the `cargo` runner setup (documented, `runner = ["qtk", "run"]`) with a Rust toolchain.
- aarch64 targets such as Raspberry Pi 5 (tool names already follow the binary's architecture,
  and `qtk doctor` picks the SDK tools from the target's CPU).
- A native Windows QEMU launcher.
- Run the gate workflow on a hosted QNX VM runner.

## Built with
python, qnx, qnx-sdp-8.0, qcc, gcov, gcovr, gdb, librcheck, addresssanitizer, aflplusplus, googletest, catch2, openssh, qemu, wsl, github-actions, claude-code

## Links
- Code: https://github.com/alandevagent/qtk (Apache-2.0). Created during the submission period (first commit
  December 9, 2026).
- Video: VIDEO_URL
- Codelab (the form's Best Codelab field):
  https://github.com/alandevagent/qtk/blob/main/docs/codelab/qtk-qnx-target-kit/qtk-qnx-target-kit.md
- Build and run instructions: the README's "Requirements" and "Install" sections name QNX SDP
  8.0, the target (QNX 8.0.0 x86_64 in QEMU) and the toolchain (`qcc` and the SDP's gcov, gdb
  and addr2line).

## How this entry differs from our other entries
qtk is a host-side tool in Python for everyday work with a target: run, logs, process states,
tests, coverage, leak checks, sanitizers. AFL++ for QNX
(https://github.com/alandevagent/aflplusplus-qnx) is a separate project: a port of the AFL++
fuzzer (C, patches, build files) and new sanitizer tooling for QNX resource managers.
`qtk fuzz` only starts that fuzzer for one program and reports the result. The two
repositories share one small script that starts the QEMU machine (`scripts/qnxvm.sh`);
nothing else is common.
(Only if CppUTest for QNX is entered too, add: "CppUTest for QNX
(https://github.com/alandevagent/cpputest-qnx) is the qnx-ports build files for that framework;
qtk only runs CppUTest programs, as it runs GoogleTest and Catch2 ones.")

## Note on QNX results
All figures above are about our own example code (test counts, coverage of `ringbuf.c`, the
bugs planted in `examples/buggy` and `examples/fuzzme`). We publish no performance or
functional evaluations of QNX itself.
