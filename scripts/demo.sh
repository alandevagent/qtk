#!/usr/bin/env bash
# A tour of qtk on a QNX 8.0 target: device commands, on-target coverage with a CI gate, then
# the quality gates: tests with JUnit and crash backtraces, leaks (librcheck), sanitizers.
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
# For the gates: GoogleTest (fetched into a cache, built with q++), buggy programs, a hang.
cache=$(bash ../../scripts/fetch-test-frameworks.sh)
make -s BUILD=build-plain GTEST=1 GTEST_DIR="$cache/googletest"
make -s -C ../buggy clean && make -s -C ../buggy && make -s -C ../buggy SAN=1
qcc -Vgcc_ntox86_64 -g -o build-plain/hang ../../tests/e2e/c/hang.c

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

say "Tests on the target: GoogleTest results, a crash with its backtrace, a hang stopped after 5 s"
step "$QTK" test --timeout 5 --junit build-plain/junit.xml build-plain/gtest_ringbuf ../buggy/build/crashy build-plain/hang

say "Memory leaks with QNX's librcheck, stacks resolved on the host"
step "$QTK" memcheck --fail-on-leak ../buggy/build/leaky
step "$QTK" memcheck --fail-on-leak build-plain/test_ringbuf

say "AddressSanitizer and UBSan on QNX (runtimes copied over, ASLR off for ASan)"
step "$QTK" sanitize ../buggy/build-san/overflow -- uaf
step "$QTK" sanitize ../buggy/build-san/overflow -- signed

say "JUnit report for CI: examples/ringbuf/build-plain/junit.xml"
