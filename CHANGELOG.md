# Changelog

All notable changes to qtk. The format follows [Keep a Changelog](https://keepachangelog.com/),
and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-09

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

[0.1.0]: https://github.com/OWNER/qtk/releases/tag/v0.1.0
