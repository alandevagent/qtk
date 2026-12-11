# Goal

Ship **qtk (QNX Target Kit)** as an entry to the QNX Global Hackathon, category
**Developer Tooling & Host Tools**.

**Hard deadline:** Dec 15, 2026, 2:00 pm EST (10:00 pm GMT+3). Submit by midday.

## What qtk is
One host-side CLI that talks to a QNX 8.0 target over SSH and gives developers:
1. **Device commands** (adb-style): `target`, `shell`, `push`, `pull`, `run`, `ps`, `logs`, `bugreport`.
2. **On-target code coverage**: `cov run` executes a `--coverage` build on the target and pulls
   `.gcda` files back; `cov report` turns them into HTML/Cobertura with the SDK's gcov and fails
   below a threshold (CI gate).

## In scope
- Everything above, working against QNX 8.0 in QEMU (x86_64) launched from WSL Ubuntu.
- `examples/ringbuf`: small C library + test used for the demo and coverage.
- README with evidence of real runs, codelab in `docs/codelab/qtk-qnx-target-kit/` (laid out as
  `markdown/<id>/<id>.md` in qnx/codelabs, claat format, so the folder copies straight into the PR).

## Out of scope
- Native-Windows QEMU launcher, GUI. (A `cargo` runner for Rust is documented in the README
  but not verified.)

## Definition of done
- [x] `uv run pytest -m "not e2e"`, `uv run ruff check`, `uv run mypy` green locally (CI runs after the
      first push).
- [x] All device commands verified against a real QNX 8.0 QEMU target (recorded).
- [x] `qtk cov report --fail-under N` produces HTML for `examples/ringbuf` and fails when coverage drops.
- [ ] Public GitHub repo, Apache-2.0 licence visible, build/run instructions naming QNX version,
      target (QEMU x86_64) and toolchain.
- [ ] Demo video < 3 min on YouTube; Devpost submission; codelab PR to github.com/qnx/codelabs.

## Rules that constrain us
- Never publish performance or functional evaluations **of QNX itself** (licence section 4.6(i)).
  Results about our own software (coverage %, test pass counts) are fine.
- Never commit or redistribute SDK files, VM images or licence keys.
- The submission description must point judges to the QNX-specific parts.
