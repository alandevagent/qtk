---
name: qnx-target
description: How to reach, boot and use the QNX 8.0 QEMU target and the QNX SDK for this project. Read before running anything on QNX, building with qcc, or using the SDK's gcov.
---

# QNX target facts for this project (verified 2026-12-09 unless marked VERIFY)

## Running commands from Windows
- Everything QNX lives in WSL distro `Ubuntu-24.04` (default user root). Repo there: `/mnt/d/Projects/QNX`.
- Pipe a script into WSL to avoid quoting problems (Git Bash):
  `MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-24.04 -u root -- bash -s < script.sh`
- Python env for qtk inside WSL is separate from Windows' `.venv`:
  `export UV_PROJECT_ENVIRONMENT=/root/.venvs/qtk UV_LINK_MODE=copy; ~/.local/bin/uv sync -q`
  then `/root/.venvs/qtk/bin/qtk`. qtk config in WSL: `/root/.config/qtk/targets.toml`, target `vm` → host `qnxvm`.

## SDK (QNX SDP 8.0 at /root/qnx800)
- `source /root/qnx800/qnxsdp-env.sh` → `QNX_HOST=/root/qnx800/host/linux/x86_64`, `QNX_TARGET=/root/qnx800/target/qnx`.
- Compiler: `qcc -Vgcc_ntox86_64` (GCC 12.2). Unistd needs `#include <unistd.h>` for getpid.
- gcov for x86_64 targets: `ntox86_64-gcov` (also `x86_64-pc-nto-qnx8.0.0-gcov`), in `$QNX_HOST/usr/bin`.
- Licence: a QNX SDP 8.0 licence is activated on this host. Never commit licence files.
- QNX Software Center: `/root/qnx/qnxsoftwarecenter/` (GUI `qnxsoftwarecenter`, CLI `qnxsoftwarecenter_clt`).
  The quick-start QEMU package (`com.qnx.qnx800.quickstart.qemu`) was not listed by the CLI; we don't need it.

## The VM
- Manage with **`scripts/qnxvm.sh start|stop|status|ip|rebuild`** (run inside WSL). It builds the image the
  first time with `mkqnximage --type=qemu --arch=x86_64 --ssh-ident=~/.ssh/id_ed25519.pub --hostname=qnxvm
  --data-size=512` in `/root/qnx_vm`, runs QEMU as systemd unit `qnxvm` (a plain background process dies
  when the WSL session ends), waits for "Startup complete", and writes SSH alias `qnxvm` into `~/.ssh/config`.
- VM: 2 CPUs, 1 GB RAM, KVM, network via libvirt bridge `virbr0` (192.168.122.0/24, DHCP); IP seen: 192.168.122.242.
- Serial console log: `/root/qnx_vm/output/qemu.out`; service log: `journalctl -u qnxvm`.
- `mkqnximage --getip` needs `arp` (package net-tools, installed).
- If `virsh net-start default` says "already in use by interface virbr0": `ip link delete virbr0`, start again.

## On the target (QNX 8.0.0, uname: `QNX qnxvm 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64`)
- SSH user root, shell `/bin/sh`. `scp` works (both directions verified through qtk).
- `pidin` and `slog2info` live in `/proc/boot/`. Real output captured in `tests/fixtures/`
  (`pidin.txt`, `slog2info.txt`, help texts). `/usr/lib` does not exist.
- Writable: `/tmp`, `/data`. `/var/dumps` does NOT exist.
- Core dumps: `dumper -U 30:30 -d /data/var/dumper -M 1000 -D cores` → cores in **`/data/var/dumper`**.

- `ls -l` prints ISO dates: `-rw-r-----  1 0 30 1658880 2026-12-09 10:50 crashy.core` (fixture `ls_dumper.txt`).
- No `uptime`; `pidin info` gives CPU, free memory and boot time. `date` is `/system/bin/date`.
- A segfaulting program exits 139 through the shell, prints "Memory fault (core dumped)", and dumper
  writes `/data/var/dumper/<name>.core`.

## pidin and slog2info formats qtk relies on (fixtures in tests/fixtures/)
- `pidin -F '%a|%b|%e|%U|%p|%J|%B|%h|%N|%200n'` → pid|tid|ppid|uid|prio|state|blocked|thread name|name|path.
  Priority looks like `10r`, `0f`, `255i`; paths often lack the leading `/`. REPLY/SEND "blocked" is a pid.
- `slog2info -f -S -t`: epoch time, `bufset.pid` (or `bufset.pid..N`), buffer (`*` marks the first line
  of a buffer), tid, code, `SLOG2_<SEVERITY>`, message. Live mode `-w`/`-W` also prints
  `bufset.pid  0  0  SLOG2_SHUTDOWN  -----ONLINE-----` lines with an empty buffer column (not log entries).
- Writing slog2 from C: `slog2_register()` + `slog2f()`, link `-lslog2` (see `tests/e2e/c/slog_hello.c`).
  A writer that exits right after `slog2f` sometimes left no entry at all; `sleep(1)` before exit fixed it.

## Gotchas found on real runs
- ssh must not read the caller's stdin for non-interactive commands (fixed in transport: `stdin=DEVNULL`).
- Request a tty for `qtk shell` only when stdin is a terminal.
- Overwriting a binary that was recently executed fails (`scp: dest open ... Failure`); `rm -f` first works.
  `qtk run` does this.

## e2e tests
`tests/e2e/` (marker `e2e`), run inside WSL with the SDK sourced; they build test programs with qcc.
7 tests cover target check, run (exit code, args, rerun), crash + core in bugreport, push/pull, ps, live logs.

## Coverage (verified 2026-12-09)
- **qcc rejects `--coverage`** ("unknown option"; `-Wc,--coverage` fails too). Compile with
  `-fprofile-arcs -ftest-coverage`, link with `-fprofile-arcs` (`-lgcov` also links).
  libgcov: `$QNX_HOST/usr/lib/gcc/x86_64-pc-nto-qnx8.0.0/12.2.0/libgcov.a`.
- The binary embeds absolute host `.gcda` paths (`strings` shows them). Without a prefix the target
  prints `profiling:/mnt:Cannot create directory ... Skip` and writes nothing.
- QNX's gcov runtime honours `GCOV_PREFIX` + `GCOV_PREFIX_STRIP` (strip = components of the build
  dir, e.g. 7 for /mnt/d/Projects/QNX/examples/ringbuf/build). Existing .gcda at the prefixed path
  are merged into: execution counts went 5 → 10 → 15 over three runs.
- `.gcno` records source paths relative to the compile directory, so run gcov from there:
  `ntox86_64-gcov -o build ringbuf.c`. gcovr 8.9 with `--gcov-executable ntox86_64-gcov` works.
- `qtk cov run` / `qtk cov report` do all of this; `examples/ringbuf` (`make COVERAGE=1`) is the demo:
  `--quick` stays below 90% line coverage, the full test is above it (our own code, fine to publish).
- After a rebuild, `.gcda` older than its `.gcno` is dropped by `cov run` instead of being merged.
- gcovr `--exclude` regexes match the path relative to the *current directory* (not `--root`):
  `'test_.*'` only works when run from the source folder; `'.*test_.*'` works from anywhere.
