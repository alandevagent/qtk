#!/usr/bin/env bash
# The qtk quality gate, as CI runs it, for examples/ringbuf on a QNX target:
#   tests (JUnit) -> coverage (Cobertura, --fail-under) -> leaks (librcheck) -> sanitizers.
# Every gate runs even when an earlier one fails; the script exits 1 if any gate failed.
# Needs the QNX SDK sourced (qnxsdp-env.sh), qtk, and a reachable target (`qtk target add`).
#   OUT=reports FAIL_UNDER=90 QTK="uv run qtk" scripts/ci-gate.sh
# Copy it for your own project: change the build lines and the binaries.
set -uo pipefail
cd "$(dirname "$0")/.."

QTK=${QTK:-qtk}
OUT=$(realpath -m "${OUT:-qtk-reports}")
FAIL_UNDER=${FAIL_UNDER:-90}
EX=examples/ringbuf
mkdir -p "$OUT"
failed=()
results=()

gate() { # name command...
  local name=$1; shift
  echo "::group::$name"
  if "$@"; then results+=("| $name | pass |"); else results+=("| $name | **FAIL** |"); failed+=("$name"); fi
  echo "::endgroup::"
}

$QTK target check || exit 1

# Builds: plain + GoogleTest, coverage-instrumented, sanitizers.
cache=$(bash scripts/fetch-test-frameworks.sh) || exit 1
make -s -C $EX BUILD=build-ci GTEST=1 GTEST_DIR="$cache/googletest" || exit 1
make -s -C $EX BUILD=build-cov COVERAGE=1 || exit 1
make -s -C $EX BUILD=build-san SAN=1 || exit 1

coverage() (
  cd $EX &&
    $QTK cov run --reset build-cov/test_ringbuf >/dev/null &&
    $QTK cov report --build-dir build-cov --exclude '.*test_.*' --fail-under "$FAIL_UNDER" \
      --cobertura "$OUT/coverage.xml" --html "$OUT/coverage"
)

gate tests $QTK test --junit "$OUT/tests.xml" $EX/build-ci/test_ringbuf $EX/build-ci/gtest_ringbuf
gate coverage coverage
gate leaks $QTK memcheck --fail-on-leak --junit "$OUT/memcheck.xml" $EX/build-ci/test_ringbuf
gate sanitizers $QTK sanitize --junit "$OUT/sanitize.xml" $EX/build-san/test_ringbuf

{
  echo "### qtk gate on QNX ($(date -u +%Y-%m-%dT%H:%MZ))"
  echo
  echo "| gate | result |"
  echo "|---|---|"
  printf '%s\n' "${results[@]}"
} | tee "$OUT/summary.md"
[ -n "${GITHUB_STEP_SUMMARY:-}" ] && cat "$OUT/summary.md" >>"$GITHUB_STEP_SUMMARY"

if [ ${#failed[@]} -gt 0 ]; then
  echo "failed gates: ${failed[*]}" >&2
  exit 1
fi
echo "all gates passed; reports in $OUT"
