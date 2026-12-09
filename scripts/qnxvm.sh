#!/usr/bin/env bash
# Build (first time) and manage a headless QNX 8.0 QEMU VM for qtk development.
# Runs inside Linux/WSL with QNX SDP 8.0 installed. Usage: scripts/qnxvm.sh start|stop|status|ip
# QNX_VM_ARCH=aarch64le gives a second VM (ssh alias qnxvm-aarch64le) that runs beside the
# x86_64 one (ssh alias qnxvm).
set -euo pipefail

SDP="${QNX_SDP:-$HOME/qnx800}"
ARCH="${QNX_VM_ARCH:-x86_64}"
case "$ARCH" in
  x86_64) SUFFIX="" ;;
  aarch64le) SUFFIX="-aarch64le" ;;
  *) echo "QNX_VM_ARCH must be x86_64 or aarch64le" >&2; exit 2 ;;
esac
VM_DIR="${QNX_VM_DIR:-$HOME/qnx_vm$SUFFIX}"
KEY="${QNX_SSH_KEY:-$HOME/.ssh/id_ed25519}"
CPUS="${QNX_VM_CPUS:-4}" # mkqnximage allows up to 4; parallel fuzzing campaigns use them
RAM="${QNX_VM_RAM:-8G}" # ASan needs >= 3 GB; AFL++ with ASan runs two ASan processes of ~1.8 GB each
UNIT="qnxvm$SUFFIX"
SSH_ALIAS="qnxvm$SUFFIX"

sdp_env() { # shellcheck disable=SC1091
  source "$SDP/qnxsdp-env.sh" >/dev/null
}

vm_ip() {
  # Newest DHCP lease on libvirt's default network for this image's MAC address.
  local mac
  mac="$(sed -n "s/^OPT_MACADDR='\(.*\)'\$/\1/p" "$VM_DIR/output/options" 2>/dev/null)"
  virsh net-dhcp-leases default 2>/dev/null |
    awk -v mac="$mac" '$5 ~ /\// && (mac == "" || $3 == mac) {split($5, a, "/"); ip = a[1]} END {print ip}'
}

build() {
  [ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -f "$KEY"
  mkdir -p "$VM_DIR"
  (cd "$VM_DIR" && sdp_env && mkqnximage --type=qemu --arch="$ARCH" --cpu="$CPUS" --ram="$RAM" --ssh-ident="$KEY.pub" \
    --hostname="qnxvm$SUFFIX" --data-size=512 --noprompt)
}

ensure_network() {
  virsh net-list --name 2>/dev/null | grep -qx default && return 0
  ip link delete virbr0 2>/dev/null || true
  virsh net-start default >/dev/null
}

write_ssh_alias() {
  local ip="$1" cfg="$HOME/.ssh/config"
  touch "$cfg" && chmod 600 "$cfg"
  if grep -q "^Host $SSH_ALIAS\$" "$cfg"; then
    sed -i "/^Host $SSH_ALIAS\$/,/^Host /s/^  HostName .*/  HostName $ip/" "$cfg"
  else
    printf 'Host %s\n  HostName %s\n  User root\n  IdentityFile %s\n  StrictHostKeyChecking accept-new\n  UserKnownHostsFile ~/.ssh/known_hosts_qnx\n' \
      "$SSH_ALIAS" "$ip" "$KEY" >>"$cfg"
  fi
}

start() {
  [ -f "$VM_DIR/output/ifs.bin" ] || build
  ensure_network
  systemctl stop "$UNIT" 2>/dev/null || true
  systemctl reset-failed "$UNIT" 2>/dev/null || true
  rm -f "$VM_DIR/output/qemu.out"
  # A systemd unit keeps QEMU alive after the calling shell (e.g. a WSL session) exits.
  systemd-run --quiet --unit="$UNIT" --description="QNX 8.0 QEMU VM" -p WorkingDirectory="$VM_DIR" \
    /bin/bash -c "source '$SDP/qnxsdp-env.sh' >/dev/null && exec mkqnximage --run"
  echo "booting..."
  for _ in $(seq 1 60); do
    grep -q "Startup complete" "$VM_DIR/output/qemu.out" 2>/dev/null && break
    sleep 2
  done
  local ip=""
  for _ in $(seq 1 30); do
    ip="$(vm_ip)"
    [ -n "$ip" ] && ping -c1 -W1 "$ip" >/dev/null 2>&1 && break
    sleep 2
  done
  [ -n "$ip" ] || { echo "VM booted but has no IP; see: journalctl -u $UNIT" >&2; exit 1; }
  write_ssh_alias "$ip"
  echo "QNX VM up at $ip (ssh $SSH_ALIAS)"
}

case "${1:-}" in
  start) start ;;
  stop) systemctl stop "$UNIT" && echo stopped ;;
  status) systemctl is-active "$UNIT" || true; echo "ip: $(vm_ip)" ;;
  ip) vm_ip ;;
  rebuild) systemctl stop "$UNIT" 2>/dev/null || true; rm -rf "$VM_DIR"; build ;;
  *) echo "usage: $0 start|stop|status|ip|rebuild" >&2; exit 2 ;;
esac
