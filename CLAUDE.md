# qtk — QNX Target Kit

@GOAL.md

## Commands (run from the repo root on Windows)
- Install/sync: `uv sync`
- Unit tests: `uv run pytest -m "not e2e"`
- Lint/format: `uv run ruff check --fix` and `uv run ruff format`
- Types: `uv run mypy`
- E2E (needs the QNX VM): run inside WSL, see the `qnx-target` and `e2e` skills.

## Where things run
- Code is edited on Windows in `D:\Projects\QNX`; unit tests run on Windows.
- The QNX SDK, `qcc`, the SDK's gcov and the QEMU VM live in **WSL Ubuntu-24.04**.
  The repo is visible there as `/mnt/d/Projects/QNX`. Run SDK commands as
  `wsl -d Ubuntu-24.04 -- bash -lc "source ~/qnx800/qnxsdp-env.sh && ..."`.

## Architecture (src/qtk)
- `transport.py` — the only module that calls `ssh`/`scp` (system OpenSSH). Everything else takes a
  `Transport` so tests use `tests/unit/fakes.py`.
- `target.py` — target config in TOML (`~/.config/qtk/targets.toml`, override with `QTK_CONFIG`).
- `device.py` — device commands; `parsers.py` — `pidin`/`slog2info` text to dicts;
  `waits.py` — who waits on whom and deadlocks, from `pidin` thread states;
  `coverage.py` — `cov run` / `cov report`; `cli.py` — argparse wiring only; `errors.py` — `QtkError`.

## Conventions
- Python >= 3.11, stdlib first; the only runtime dependency is `gcovr`.
- `mypy --strict` must pass; ruff rules in `pyproject.toml`.
- Every command supports `--json`. Exit codes: target program's code for `run`; 0 ok; 1 tool error
  (`QtkError`, one-line message, no traceback); 2 usage error.
- Parser tests use **real** output captured from the QNX VM in `tests/fixtures/`. Never invent
  QNX output formats — capture them.
- Don't guess QNX facts (paths, flags, tool names). Check the VM or QNX docs and record what you
  learn in `.claude/skills/qnx-target/SKILL.md`.
- Small commits straight to `main`; never push without the user saying so.
