#!/usr/bin/env bash
# Fetch pinned C/C++ test frameworks into a cache outside the repo (they are not vendored) and
# build GoogleTest for QNX with the SDK's q++. Used by examples/ringbuf (make GTEST=1) and the
# e2e tests of `qtk test`. Run on Linux/WSL with qnxsdp-env.sh sourced.
#   scripts/fetch-test-frameworks.sh        # prints the cache folder
set -euo pipefail

CACHE="${QTK_CACHE:-$HOME/.cache/qtk}"
VARIANT="${VARIANT:-gcc_ntox86_64}"
mkdir -p "$CACHE"

# Only x86_64 has been built and run on QNX 8.0 so far; its archiver is named like this.
case "$VARIANT" in
  gcc_ntox86_64) AR=x86_64-pc-nto-qnx8.0.0-ar ;;
  *) echo "VARIANT=$VARIANT is not verified yet; only gcc_ntox86_64 is" >&2; exit 2 ;;
esac

fetch() { # name tag commit url: clone the tag, check it is the commit we reviewed
  local dest="$CACHE/$1"
  [ -d "$dest" ] && return
  local tmp
  tmp=$(mktemp -d "$CACHE/.fetch-XXXXXX")
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$2" "$4" "$tmp"
  if [ "$(git -C "$tmp" rev-parse HEAD)" != "$3" ]; then
    rm -rf "$tmp"
    echo "$1 $2 is not commit $3; refusing to use it" >&2
    exit 1
  fi
  mv "$tmp" "$dest" # only a complete, checked clone lands in the cache
}

fetch googletest v1.15.2 b514bdc898e2951020cbdca1304b75f5950d1f59 https://github.com/google/googletest.git
fetch catch2 v2.13.10 182c910b4b63ff587a3440e08f84f70497e49a81 https://github.com/catchorg/Catch2.git
fetch cpputest v4.0 67d2dfd41e13f09ff218aa08e2d35f1c32f032a1 https://github.com/cpputest/cpputest.git

# GoogleTest: two translation units, no cmake needed.
out="$CACHE/googletest/qnx-$VARIANT"
if [ ! -f "$out/libgtest_main.a" ]; then
  mkdir -p "$out"
  src="$CACHE/googletest/googletest"
  for unit in gtest-all gtest_main; do
    q++ -V"$VARIANT" -std=gnu++17 -O1 -g -I"$src/include" -I"$src" -c "$src/src/$unit.cc" \
      -o "$out/$unit.o"
  done
  "$AR" rcs "$out/libgtest.a" "$out/gtest-all.o"
  "$AR" rcs "$out/libgtest_main.a" "$out/gtest_main.o"
fi
# CppUTest: its build sets platform defines, so it goes through cmake with QNX's compilers.
# Install prefix: $CACHE/cpputest/qnx-$VARIANT/{include,lib}.
cpu="${VARIANT#gcc_nto}"
cu="$CACHE/cpputest/qnx-$VARIANT"
if [ ! -f "$cu/lib/libCppUTest.a" ]; then
  if command -v cmake >/dev/null; then
    cmake -S "$CACHE/cpputest" -B "$cu/build" -DCMAKE_SYSTEM_NAME=QNX       -DCMAKE_SYSTEM_PROCESSOR="$cpu" -DCMAKE_BUILD_TYPE=RelWithDebInfo       -DCMAKE_C_COMPILER=qcc -DCMAKE_C_COMPILER_TARGET="$VARIANT"       -DCMAKE_CXX_COMPILER=q++ -DCMAKE_CXX_COMPILER_TARGET="${VARIANT}_cxx"       -DTESTS=OFF -DCMAKE_INSTALL_PREFIX="$cu" -DCMAKE_INSTALL_LIBDIR=lib >/dev/null
    cmake --build "$cu/build" -j "$(nproc)" >/dev/null
    cmake --install "$cu/build" >/dev/null
  else
    echo "cmake not found; skipping CppUTest (GoogleTest and Catch2 are ready)" >&2
  fi
fi
echo "$CACHE"
