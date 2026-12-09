---
name: qnx-target
description: How to reach, boot and use the QNX 8.0 QEMU target and the QNX SDK for this project. Read before running anything on QNX, building with qcc, or using the SDK's gcov.
---

# QNX target facts for this project

Facts marked **VERIFY** are expected from QNX docs but not yet confirmed on this machine.
Replace them with what you actually observe, and add new facts as you learn them.

## Host layout
- SDK and VM live in WSL distro `Ubuntu-24.04`. Repo path there: `/mnt/d/Projects/QNX`.
- SDK environment: `source ~/qnx800/qnxsdp-env.sh` (**VERIFY** install path).
- Run SDK commands from Windows as:
  `wsl -d Ubuntu-24.04 -- bash -lc "source ~/qnx800/qnxsdp-env.sh && <command>"`

## The VM
- Created with `mkqnximage --type=qemu --arch=x86_64 --ssh-ident=$HOME/.ssh/id_ed25519.pub`
  in `~/qnx_vm` (**VERIFY** flags with `mkqnximage --help`).
- Start: `cd ~/qnx_vm && mkqnximage --run` (**VERIFY**). Get IP: `mkqnximage --getip` (**VERIFY**).
- Run it in the background and tail its log with Monitor rather than blocking a turn.
- SSH: user `root` (**VERIFY**), host = IP above, key `~/.ssh/id_ed25519`.

## On-target tools
- Process list: `pidin` (**VERIFY** output columns; capture to `tests/fixtures/`).
- Logs: `slog2info`, follow with `slog2info -w` (**VERIFY**).
- Core files: `/var/dumps` (**VERIFY**; depends on `dumper` running).

## Coverage
- Compile/link with `qcc -Vgcc_ntox86_64 --coverage` (**VERIFY**).
- SDK gcov binary: `ntox86_64-gcov` (**VERIFY** with `ls $QNX_HOST/usr/bin/*gcov*`).
- On the target, redirect `.gcda` output with `GCOV_PREFIX` and `GCOV_PREFIX_STRIP`.
