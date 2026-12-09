#!/usr/bin/env bash
# A tour of qtk on a QNX 8.0 target: device commands, then on-target coverage with a CI gate.
# Run on Linux/WSL from the repo root with the QNX SDK sourced and a default qtk target set:
#   source ~/qnx800/qnxsdp-env.sh && scripts/demo.sh
# Shows only our own programs' output and coverage, never measurements of QNX itself.
set -uo pipefail

QTK="${QTK:-qtk}"
cd "$(dirname "$0")/../examples/ringbuf"

if [ -t 1 ]; then bold=$'\033[1m'; dim=$'\033[2m'; reset=$'\033[0m'; else bold=""; dim=""; reset=""; fi
shown() { # the command as you would type it: quote only words that need it
  local out="" word
  for word in "$@"; do
    if [[ "$word" =~ ^[A-Za-z0-9_./=:-]+$ ]]; then out+=" $word"; else out+=" '$word'"; fi
  done
  printf '%s' "${out# }"
}
step() { # print the command, run it, show its exit code
  printf '\n%s$ %s%s\n' "$bold" "$(shown "$@")" "$reset"
  "$@"
  local rc=$?
  printf '%s[exit %d]%s\n' "$dim" "$rc" "$reset"
}
say() { printf '\n%s# %s%s\n' "$bold" "$*" "$reset"; }

say "Build the example twice: plain, and instrumented for coverage (qcc, x86_64)"
make -s clean
make -s BUILD=build-plain
make -s COVERAGE=1
qcc -Vgcc_ntox86_64 -o build-plain/slog_hello ../../tests/e2e/c/slog_hello.c -lslog2

say "Device commands"
step "$QTK" target check
step "$QTK" run build-plain/test_ringbuf --quick
step "$QTK" ps sshd
step "$QTK" ps --blocked
step "$QTK" run build-plain/slog_hello "hello from the qtk demo"
step "$QTK" logs --buffer qtk_test --tail 1
step "$QTK" bugreport --no-cores -o /tmp/qtk-demo-bugreport.zip

say "Coverage: the quick test subset is not enough..."
step "$QTK" cov run --reset build/test_ringbuf --quick
step "$QTK" cov report --build-dir build --exclude '.*test_.*' --fail-under 90

say "...the full suite, accumulated on the target, passes the gate"
step "$QTK" cov run build/test_ringbuf
step "$QTK" cov report --build-dir build --exclude '.*test_.*' --fail-under 90 --html build/coverage

say "HTML report: examples/ringbuf/build/coverage/index.html"
