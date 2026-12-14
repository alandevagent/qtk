# Goal

Ship **qtk (QNX Target Kit)** as an entry to the QNX Global Hackathon, category
**Developer Tooling & Host Tools**.

**Hard deadline:** Dec 15, 2026, 2:00 pm EST (10:00 pm GMT+3). Submit by midday.

## What qtk is
One host-side CLI that talks to a QNX 8.0 target over SSH and gives developers:
1. **Device commands** (adb-style): `target`, `shell`, `push`, `pull`, `run`, `ps`, `logs`,
   `bugreport`, `backtrace`, `forward`/`reverse`, `doctor`.
2. **Quality gates for code running on the target**, each with an exit status for CI:
   - `cov run` / `cov report --fail-under N`: coverage with the SDK's gcov;
   - `test`: GoogleTest/Catch2/CppUTest results as JUnit, with crash backtraces;
   - `memcheck`: leaks from QNX's `librcheck`; `sanitize`: ASan/UBSan; `fuzz`: AFL++ for QNX.
3. **Who waits on whom**: `ps --blocked` reads SEND/REPLY/MUTEX thread states and reports
   deadlocks (`--fail-on-deadlock`).

## In scope
- Everything above, working against QNX 8.0 in QEMU (x86_64) launched from WSL Ubuntu.
- Examples built with `qcc`: `examples/ringbuf` (coverage, tests), `examples/buggy` (crash,
  leak, memory errors), `examples/fuzzme` (fuzzing), `examples/deadlock` (deadlocks).
- README with evidence of real runs, codelab in `docs/codelab/qtk-qnx-target-kit/` (laid out as
  `markdown/<id>/<id>.md` in qnx/codelabs, claat format, so the folder copies straight into a PR).

## Out of scope
- Native-Windows QEMU launcher, GUI. (A `cargo` runner for Rust is documented in the README
  but not verified.)

## Definition of done
- [x] `uv run pytest -m "not e2e"`, `uv run ruff check`, `uv run mypy` green locally and in CI.
- [x] All commands verified against a real QNX 8.0 QEMU target (end-to-end tests in `tests/e2e/`).
- [x] `qtk cov report --fail-under N` produces HTML for `examples/ringbuf` and fails when coverage drops.
- [x] Public GitHub repo (github.com/alandevagent/qtk), Apache-2.0 licence visible, build/run
      instructions naming QNX version, target (QEMU x86_64) and toolchain.
- [ ] Demo video < 3 min on YouTube; Devpost submission. (A codelab PR to github.com/qnx/codelabs
      is optional; the codelab's address in this repository goes on the form.)

## Rules that constrain us
- Never publish performance or functional evaluations **of QNX itself** (licence section 4.6(i)).
  Results about our own software (coverage %, test pass counts) are fine.
- Never commit or redistribute SDK files, VM images or licence keys.
- The submission description must point judges to the QNX-specific parts.
