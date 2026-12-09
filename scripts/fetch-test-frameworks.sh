#!/usr/bin/env bash
# Fetch pinned C/C++ test frameworks into a cache outside the repo (they are not vendored) and
# build GoogleTest for QNX with the SDK's q++. Used by examples/ringbuf (make GTEST=1) and the
# e2e tests of `qtk test`. Run on Linux/WSL with qnxsdp-env.sh sourced.
#   scripts/fetch-test-frameworks.sh        # prints the cache folder
set -euo pipefail

CACHE="${QTK_CACHE:-$HOME/.cache/qtk}"
VARIANT="${VARIANT:-gcc_ntox86_64}"
GTEST_TAG=v1.15.2
CATCH2_TAG=v2.13.10
mkdir -p "$CACHE"

fetch() { # name tag url
  [ -d "$CACHE/$1" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch "$2" "$3" "$CACHE/$1"
}

fetch googletest "$GTEST_TAG" https://github.com/google/googletest.git
fetch catch2 "$CATCH2_TAG" https://github.com/catchorg/Catch2.git

# GoogleTest: two translation units, no cmake needed.
out="$CACHE/googletest/qnx-$VARIANT"
if [ ! -f "$out/libgtest_main.a" ]; then
  mkdir -p "$out"
  src="$CACHE/googletest/googletest"
  for unit in gtest-all gtest_main; do
    q++ -V"$VARIANT" -std=gnu++17 -O1 -g -I"$src/include" -I"$src" -c "$src/src/$unit.cc" \
      -o "$out/$unit.o"
  done
  x86_64-pc-nto-qnx8.0.0-ar rcs "$out/libgtest.a" "$out/gtest-all.o"
  x86_64-pc-nto-qnx8.0.0-ar rcs "$out/libgtest_main.a" "$out/gtest_main.o"
fi
echo "$CACHE"
