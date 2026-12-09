# qtk — QNX Target Kit

Device commands and on-target code coverage for **QNX 8.0**, from your host.

> Work in progress for the QNX Global Hackathon (Developer Tooling & Host Tools).

## What it does
| Command | Does |
|---|---|
| `qtk target add/list/use` | Manage QNX targets reachable over SSH |
| `qtk shell` | Open a shell on the target |
| `qtk push` / `qtk pull` | Copy files to/from the target |
| `qtk run <binary> [args]` | Copy a binary to the target, run it, return its exit code |
| `qtk ps` | Processes and threads (`pidin`) as a table or JSON *(in progress)* |
| `qtk logs` | System logs (`slog2info`), live and filterable *(in progress)* |
| `qtk bugreport` | Collect logs, process list and core files into one zip *(in progress)* |
| `qtk cov run` / `qtk cov report` | Code coverage of your code running on the target *(in progress)* |

## Requirements
- Python 3.11+ and OpenSSH on the host (Windows, Linux or macOS).
- A QNX 8.0 target reachable over SSH (tested with QEMU x86_64 images from `mkqnximage`).
- QNX SDP 8.0 (free for non-commercial use via QNX Everywhere) for building and for `cov report`.

## Install
```sh
uv tool install git+https://github.com/<you>/qtk   # or: pip install .
```

## Licence
Apache-2.0
