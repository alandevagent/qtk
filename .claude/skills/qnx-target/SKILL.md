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

## Machine facts (observed 2026-12-09)
- WSL 3.0.5, WSLg present, `Ubuntu-24.04` installed, default user **root** (set in `/etc/wsl.conf`,
  systemd enabled). `/dev/kvm` exists; 24 cores, 15 GB RAM.
- SSH key for the target: `/root/.ssh/id_ed25519` inside WSL.
- apt mirror switched to `tr.archive.ubuntu.com` (default mirror was ~0.17 MB/s here, tr ~4.8 MB/s).
- Installed: QEMU 8.2.2, libvirt (network `default` autostarts, bridge `virbr0` 192.168.122.1/24 with
  DHCP), `/etc/qemu/bridge.conf` = `allow virbr0`, setuid `qemu-bridge-helper`, uv 0.13.13, GTK/WebKit
  libs for the QNX Software Center GUI (runs through WSLg).
- If `virsh net-start default` says "already in use by interface virbr0": `ip link delete virbr0`
  then start it again.
- From Windows, pipe scripts into WSL to avoid quoting problems:
  `wsl.exe -d Ubuntu-24.04 -u root -- bash -s < script.sh` (Git Bash: prefix `MSYS_NO_PATHCONV=1`).

## Quick Start Target Image (from QNX docs, 2026-09-24)
- QSC package `com.qnx.qnx800.quickstart.qemu` → `~/qnx800/images/qemu`; run `unpack_qemu_image.sh`
  there → `~/qnx800/images/qemu/qemu`. Then `source ~/qnx800/qnxsdp-env.sh`, cd into it, `mkqnximage --run`.
- Defaults: 8 CPUs, 4 GB RAM, 720p window. Networking uses bridge `virbr0` (needs
  `libvirt-daemon-system bridge-utils`, `/etc/qemu/bridge.conf` with `allow virbr0`).
- IP: `mkqnximage --getip` from another terminal in the same folder. Stop: `mkqnximage --stop`.
- Ubuntu 24.04 packages per docs: `qemu-system qemu-utils qemu-user qemu-user-binfmt qemu-block-extra
  libvirt-daemon-system libvirt-clients libguestfs-tools bridge-utils`. QEMU 8 (Ubuntu's) is fine
  without Vulkan.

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
