# Devpost submission draft — qtk (QNX Target Kit)

Paste each section into the matching Devpost field. Replace `REPO_URL` and `VIDEO_URL` once
they exist.

---

## Project name
qtk — QNX Target Kit

## Elevator pitch (one line, ≤ 200 characters)
One host command for QNX 8.0 targets: run programs, read slog2 logs, see who is blocked on
whom, grab crash bug reports, and measure code coverage of your code running on QNX with a CI gate.

## Category
Developer Tooling & Host Tools

## About the project

### Inspiration
Working on a QNX target from a laptop means a lot of separate `scp`, `ssh`, `pidin` and
`slog2info` commands. Android developers get all of that from one tool, `adb`. And code
coverage of code *running on the target* is hard to get at all: a `--coverage` build tries to
write its data to the build machine's folders, which don't exist on QNX.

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
  SDK's `ntox86_64-gcov`. It exits 1 when coverage drops below the threshold: a CI gate for
  code that runs on QNX.

Every command has `--json` output.

### Where the QNX-specific parts are (for judges)
- `src/qtk/coverage.py`: on-target coverage. It reads the `.gcda` paths embedded in the binary,
  works out `GCOV_PREFIX`/`GCOV_PREFIX_STRIP` so QNX's gcov runtime writes under `/tmp`,
  uploads earlier counts so runs add up on the target, drops data from older builds, and
  copies the results back.
- `src/qtk/parsers.py`: parsers for `pidin -F` and `slog2info` (including live-mode markers and
  multi-buffer sets), tested against output captured from a real QNX 8.0 target
  (`tests/fixtures/`).
- `src/qtk/device.py`, `src/qtk/bugreport.py`: QNX behaviours found on the real target, such as
  a recently run binary that can't be overwritten, `dumper`'s core directory, and ISO dates in
  QNX's `ls`.
- `examples/ringbuf`: the coverage demo, built with `qcc`.
- `tests/e2e/`: 9 end-to-end tests that run against a real QNX 8.0 VM.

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
  - the `dumper` core directory is read from its own command line.
- **Engineering:** mypy --strict and ruff; 100+ unit tests with a fake transport; CI on
  Windows and Linux; code review and security review before release.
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
- **An exclusion pattern that silently failed.** Following our own codelab exposed that
  gcovr's `--exclude` matches paths from the current folder, so `test_.*` silently included
  the test file when run from the repo root.

### Accomplishments that we're proud of
- The coverage gate works end to end on real QNX. The quick test subset reaches 75% line
  coverage and the gate fails. The full suite, accumulated on the target, reaches 96% and passes.
- A codelab in the qnx/codelabs format that we followed step by step on a fresh setup.

### What we learned
How QNX's gcov runtime, `pidin` thread states, slog2 buffer sets and `dumper` behave in
practice, and how to drive them from a host tool.

### What's next for qtk
- A `cargo` runner for Rust on QNX.
- aarch64 targets such as Raspberry Pi 5 (`--gcov ntoaarch64-gcov`).
- A native Windows QEMU launcher.
- A GitHub Action that runs the coverage gate against a QNX VM.

## Built with
python, qnx, qnx-sdp-8.0, qcc, gcov, gcovr, openssh, qemu, wsl, claude-code

## Links
- Code: REPO_URL (Apache-2.0)
- Video: VIDEO_URL
- Codelab PR: CODELAB_PR_URL

## Note on QNX results
All figures above are about our own example code (test counts, coverage of `ringbuf.c`). We
publish no performance or functional evaluations of QNX itself.
