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
- VM: 4 CPUs, 8 GB RAM (`OPT_CPU`/`OPT_RAM` in `~/qnx_vm/output/options` and `~/qnx_vm/local/options`;
  qnxvm.sh builds new VMs with `QNX_VM_CPUS`=4, `QNX_VM_RAM`=8G), KVM, network via libvirt bridge `virbr0` (192.168.122.0/24, DHCP); IP seen: 192.168.122.242.
- Serial console log: `/root/qnx_vm/output/qemu.out`; service log: `journalctl -u qnxvm`.
- `mkqnximage --getip` needs `arp` (package net-tools, installed).
- If `virsh net-start default` says "already in use by interface virbr0": `ip link delete virbr0`, start again.

## On the target (QNX 8.0.0, uname: `QNX qnxvm 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64`)
- SSH user root, shell `/bin/sh`. `scp` works (both directions verified through qtk).
- `pidin` and `slog2info` live in `/proc/boot/`. Real output captured in `tests/fixtures/`
  (`pidin.txt`, `slog2info.txt`, help texts). `/usr/lib` does not exist.
- Writable: `/tmp` (a link to `/data/var/tmp`), `/data`. `/var/dumps` does NOT exist. `/data` is only
  ~515 MB (`--data-size=512`): a dumped ASan process (~1.8 GB of memory) or long AFL++ runs fill it, and
  then afl-fuzz stops with "No space left on device". Use `ulimit -c 0` for ASan replays. (Dec 10)
- No `pkill`: stop processes by name with `slay -f <name>` (or `kill` the pids from `pidin -F '%a %A'`).
- Core dumps: `dumper -U 30:30 -d /data/var/dumper -M 1000 -D cores` → cores in **`/data/var/dumper`**.

- `ls -l` prints ISO dates: `-rw-r-----  1 0 30 1658880 2026-12-09 10:50 crashy.core` (fixture `ls_dumper.txt`).
- No `uptime`; `pidin info` gives CPU, free memory and boot time. `date` is `/system/bin/date`.
  First line: `CPU:X86_64 Release:8.0.0  FreeMem:7917MB/8191MB BootTime:...` (fixture `pidin_info.txt`).
  `uname -m` says `x86pc`, not x86_64; use `pidin info`'s CPU field for the architecture.
- `df -k /tmp` prints one line and **no header**: device, KB total, used, free, %, mount (fixture
  `df_k_tmp.txt`); `df -P` adds a header and counts 512-byte blocks.
- Default library path: `getconf _CS_LIBPATH` → `/proc/boot:/system/lib:/system/lib/dll`;
  `librcheck.so` is in `/system/lib`. `tr` exists. (Dec 10)
- **WSL stops the VM when it goes idle**: with no WSL process left running, the distro shuts down
  and the `qnxvm` systemd unit with it (fuzz campaigns died this way). For long work keep one
  `wsl.exe -d Ubuntu-24.04 -- sleep 86400` running. (Dec 10)
- AFL++ names its output files `id:000000,sig:06,...`; ':' cannot exist in Windows file names,
  so `qtk fuzz` renames them with `tr : _` on the target before pulling.
- A segfaulting program exits 139 through the shell, prints "Memory fault (core dumped)", and dumper
  writes `/data/var/dumper/<name>.core`.

## pidin and slog2info formats qtk relies on (fixtures in tests/fixtures/)
- `pidin -F '%a|%b|%e|%U|%p|%J|%B|%h|%N|%200n'` → pid|tid|ppid|uid|prio|state|blocked|thread name|name|path.
  Priority looks like `10r`, `0f`, `255i`; paths often lack the leading `/`. REPLY/SEND "blocked" is a pid.
- MUTEX "blocked" is `(0x<mutex address>) <pid>-<tid>`, the thread holding the mutex, with the tid
  zero-padded to two digits: `(0x20ccd3e010) 102035480-02` (fixture `pidin_deadlock.txt`, Dec 14).
- A server that `MsgSend()`s to a client that is REPLY-blocked on it shows as server `SEND <client pid>`
  and client `REPLY <server pid>` (`examples/deadlock`). pidin names the process a thread waits on,
  not which of its threads owes the reply; `qtk ps --blocked` therefore calls a cycle a deadlock only
  when every thread of the processes in it is stuck, and a "send cycle" otherwise.
- `slog2info -f -S -t`: epoch time, `bufset.pid` (or `bufset.pid..N`), buffer (`*` marks the first line
  of a buffer), tid, code, `SLOG2_<SEVERITY>`, message. Live mode `-w`/`-W` also prints
  `bufset.pid  0  0  SLOG2_SHUTDOWN  -----ONLINE-----` lines with an empty buffer column (not log entries).
- Writing slog2 from C: `slog2_register()` + `slog2f()`, link `-lslog2` (see `tests/e2e/c/slog_hello.c`).
  In our setup a writer that exited right after `slog2f` sometimes left no entry; the test program
  sleeps 1 s before it exits.

## Gotchas found on real runs
- ssh must not read the caller's stdin for non-interactive commands (fixed in transport: `stdin=DEVNULL`).
- Request a tty for `qtk shell` only when stdin is a terminal.
- Overwriting a binary that was recently executed fails (`scp: dest open ... Failure`); `rm -f` first works.
  `qtk run` does this.

## e2e tests
`tests/e2e/` (marker `e2e`), run inside WSL with the SDK sourced; they build test programs with qcc.
They cover target check, run (exit code, args, rerun), crash + core in bugreport, push/pull, ps, live logs,
and the later commands (coverage, test, memcheck, sanitize, stack, fuzz, doctor).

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

## Timeouts, crashes and backtraces (verified 2026-12-09)
- The target has `/system/bin/timeout` (GNU-like, no usage text): `timeout -k 2 T prog` exits **124**
  when it times out (SIGTERM), `-s KILL` gives 137. A shell `sleep`-based watchdog does NOT work:
  sshd keeps the session open until the sleep ends.
- `/tmp` on the target is `/data/var/tmp`. A segfault exits **139** and dumper writes
  `/data/var/dumper/<name>.core`; `[ core -nt stamp ]` (test -nt) works in QNX `sh` for "fresh".
- Host gdb: `ntox86_64-gdb -nx -batch -iex "set auto-load off" -ex bt BINARY CORE` gives a full
  symbolised backtrace for a `-g` build (fixture: `gdb_bt_crashy.txt`). `coreinfo CORE` also works.

## librcheck memory analysis (verified; output format is undocumented, fixture `rcheck_leaky_traced.txt`)
- On the VM image: `librcheck.so`, `libunwind.so.8`. Run with
  `LD_PRELOAD=librcheck.so MALLOC_FILE=<path> MALLOC_DUMP_LEAKS=1 MALLOC_TRACEBTDEPTH=8 MALLOC_START_TRACING=1`.
- The file is an event stream: `EV={n,..,LIB,pid,type=load,lib={file="…",text=0xBASE,sz=…}}`,
  `EV={…,ALLOC|FREE,pid,loc={fn=malloc,bt={0x…,…}},ptr={…}}` and
  `EV={…,LEAK,pid,dh={uptr=0x…,fn=malloc,sz=40,usz=32,flag={use},bt={0x…,…}}}`, each followed by `E`.
- Without `MALLOC_START_TRACING=1` the LEAK event has no `bt`. Symbolise with
  `ntox86_64-addr2line -f -C -e BINARY <addr - text base of that binary>` (binaries are PIE).

## Sanitizers (verified)
- Compile `-fsanitize=address,undefined` and link with `-fsanitize=… -lasan -lubsan` (qcc does not add
  the libraries). SDK libs: `$QNX_TARGET/x86_64/lib/libasan.so.8`, `libubsan.so.1`; the VM image lacks
  them, so push them to e.g. `/tmp/qtk/lib` and set `LD_LIBRARY_PATH`.
- In our setup every ASan process takes about 1.8 GB of RAM as soon as it starts, whatever `ASAN_OPTIONS` say
  (measured Dec 10 with `pidin info` FreeMem). AFL++ with ASan keeps two alive (fork server + child), so
  at 4G campaigns ran out of memory after a while. Memory comes back as soon as a process exits. Run only
  one ASan process tree at a time even on 8G: a concurrent ASan replay killed an ASan campaign.
- ASan on QNX needs **≥ 3 GB RAM** ("This sanitizer needs at least 3G of RAM") and **ASLR off**: run it as
  `on -ad ./prog`. The VM runs with `OPT_RAM='8G'`.
- Reports go to stderr (same text as `log_path` files); `ASAN_OPTIONS=exitcode=86` marks ASan findings.
  UBSan only prints `file:line:col: runtime error: …` and keeps going (exit 0) unless `halt_on_error=1`.
  Frames look like `#0 0x8049538  (/path/prog+0x1538)`; `addr2line -e prog 0x1538` resolves the offset.
  Fixtures: `asan_uaf.txt`, `asan_overflow.txt`, `ubsan_signed.txt`.

### File times and `-nt` (verified Dec 9)
- `test`'s `-nt` compares whole seconds on QNX 8.0: a file written in the same second as a stamp is
  **not** newer than it. To find a core written since a run started use
  `[ -f core ] && ! [ stamp -nt core ]` (core not older than the stamp).

### Test frameworks (verified Dec 9)
- GoogleTest v1.15.2 builds with `q++ -Vgcc_ntox86_64 -std=gnu++17` from its two sources
  (`gtest-all.cc`, `gtest_main.cc`), no cmake. Test programs must link **`-lregex`** (QNX keeps
  POSIX regcomp/regexec in libregex). The SDK archiver is `x86_64-pc-nto-qnx8.0.0-ar`
 (also `ntox86_64-ar`; `ntoaarch64-ar` for aarch64le).
- Catch2 v2.13.10 single header works with q++ as is. `-r junit -o FILE` writes JUnit XML.
- Real reports: `tests/fixtures/gtest_mixed.xml`, `tests/fixtures/catch2_mixed.xml`.
- CppUTest v4.0 builds unchanged with cmake (`apt install cmake` in WSL):
  `-DCMAKE_SYSTEM_NAME=QNX -DCMAKE_C_COMPILER=qcc -DCMAKE_C_COMPILER_TARGET=gcc_ntox86_64
  -DCMAKE_CXX_COMPILER=q++ -DCMAKE_CXX_COMPILER_TARGET=gcc_ntox86_64_cxx`. CMake's QNX module turns
  the targets into `-V`; it also passes `-lang-c++`, which qcc warns is deprecated (harmless).
  In a toolchain file, `CMAKE_SYSTEM_PROCESSOR` must be added to
  `CMAKE_TRY_COMPILE_PLATFORM_VARIABLES`, or try_compile runs `qcc -Vgcc_nto` and fails.
- CppUTest's own suites pass on the VM: CppUTestTests 850 tests (52 ignored), CppUTestExtTests
  518 (2 ignored); the ignored ones are `IGNORE_TEST` in CppUTest's sources.
- CppUTest `-ojunit` prints nothing on the console and writes `cpputest_<Group>.xml` per group in
  the cwd; a group that runs in two parts keeps only its last part (upstream, also on Linux).
  `-ln` lists every selected test as `Group.Name` (respects `-g`). Messages encode line breaks
  as `{newline}`. Real report: `tests/fixtures/cpputest_Math.xml`.

### Port forwarding (verified Dec 9)
- The VM's sshd (`/system/bin/sshd -f /system/etc/ssh/sshd_config`) sets nothing about forwarding, so
  OpenSSH's defaults apply: `ssh -N -L` and `ssh -N -R` both work. Checked: the target's SSH banner
  through `-L 127.0.0.1:2299:127.0.0.1:22`, and `curl` on the target reaching a host server via `-R`.
- With `-o ExitOnForwardFailure=yes` a busy local port makes ssh exit 255 ("Address already in use").
- The VM image has `curl` but no `nc`/`telnet`.
- `UBSAN_OPTIONS=print_stacktrace=1` gives UBSan findings the same `#n 0x… (prog+0xOFF)` stack as ASan.
  `qtk sanitize` copies the runtimes to `/tmp/qtk/lib` only when the size differs.

## Fuzzing with AFL++ (verified 2026-12-10, AFL++ v5.03c, x86_64)
- QNX headers lack `<endian.h>`, `<sys/syscall.h>`/`syscall()` and `struct dirent.d_type`
  (no `DT_REG` etc.); sockets (`socket`, `getaddrinfo`) are in `-lsocket`. No SysV shm in AFL++'s
  probe, so AFL++ uses its mmap mode (`-DUSEMMAP=1`, `shm_open`), which works.
- GCC on the SDK supports only `-fsanitize-coverage=trace-pc` and `trace-cmp` (no `trace-pc-guard`).
- The SDK's GCC 12.2 ships plugin headers (incl. gmp.h) at `$(ntox86_64-gcc -print-file-name=plugin)`;
  a plugin built with the host's g++ 13 against them loads in `qcc -fplugin=...` and works.
- On the VM: the AFL++ fork server works, `afl-showmap` coverage grows with input depth, signal 11 is
  detected, and `afl-fuzz -V 90` found a 4-byte magic crash. Run with
  `AFL_NO_UI=1 AFL_SKIP_CPUFREQ=1`. Do not publish execs/sec (speed claims about QNX are off limits).
- aarch64le: AFL++, the runtime and instrumented programs build with `ntoaarch64-gcc`'s plugin
  headers, but an aarch64 QEMU image cannot be built here: `mkqnximage --arch=aarch64le` fails
  with "Host file 'startup-qemu-virt' not available" (the SDK has only x86 startups; the QEMU
  aarch64 BSP must be installed from QNX Software Center). `scripts/qnxvm.sh` takes
  `QNX_VM_ARCH=aarch64le` for when it is.
- `qcc -fsanitize=address` compiles but does not link libasan; AFL++ patch 0005 makes `afl-cc` add
  `-lasan`/`-lubsan` for QNX. With `afl-cc` in GCC-plugin mode `-fsanitize=fuzzer` links libAFLDriver.a;
  give it only at link time (GCC rejects `-fsanitize=fuzzer-no-link`).
- C++ with ASan: programs that use `std::deque` need two ASan container hooks at link time; no-op
  definitions provide them (aflplusplus-qnx `targets/libcxx-asan-shim.c`), a toolchain compatibility
  workaround.
- QNX libc has no `getrandom`, `arc4random_buf` or `getentropy`; `/dev/urandom` exists.
- `qcc -c -o x.o` treats `-l` flags as input files; and `qcc -c a/x.c b/x.c` writes both to `x.o`.
- The SDK has `ntox86_64-ar`, `ntox86_64-addr2line`, `ntox86_64-gdb` (reads dumper cores with
  `set sysroot $QNX_TARGET/x86_64`).

## Resource managers under a fuzzer (verified 2026-12-10)
- A process cannot `open()` a path it registered itself unless `resmgr_attach()` got
  `_RESMGR_FLAG_SELF` (0x0200); without it `open` fails with ENOENT.
- ASan + thread-specific data: ASan builds (SDK libasan.so.8) that set a thread-specific-data key
  created after start-up, as resource managers do on their first connect message, need
  aflplusplus-qnx `targets/asan-tsd-shim.c` (a `realloc` wrapper for calls from
  `pthread_setspecific`): a toolchain compatibility workaround.
- AFL++ persistent mode with a second thread alive at `raise(SIGSTOP)`: afl-fuzz forked a new child
  per input and the stopped ones piled up (hundreds in seconds). A plain fork/stop/SIGCONT test
  with a thread worked, so the exact cause is not known; rmfuzz avoids it by running the dispatch
  thread only during each input.
- Cores of ASan processes: ASan sets RLIMIT_CORE to 0 unless `ASAN_OPTIONS=disable_coredump=0`;
  cap the size with `ulimit -c 200000` (the 515 MB /data). gdb on a capped core does not find the
  libraries: `add-symbol-file $QNX_TARGET/x86_64/lib/libasan.so.8 -o <base>` with bases from
  `pidin -p <pid> mem` (stable under `on -ad`).
- `use dumper` options seen: `-d dir`, `-m` (no memory), `-p pid` (dump a running process),
  `-s size`, `-H size`, `-I` (pid in name).

## Users, time limits and files in use (verified 2026-12-10)
- The image has ordinary users: `qnxuser` (uid 1000) and `user1`..`user6`. `on -u qnxuser <cmd>`
  runs as that user with its own group; `on -u 1000 <cmd>` gives uid 1000 but keeps gid 0.
- `/system/bin/timeout N <cmd>` exists; it exits with 124 when the time ran out, else with the
  command's status.
- scp could not replace a program or library on the target right after it had run
  (`dest open ...: Failure`), seen again with afl-tmin and libasan.so.8 (qtk's `run` already
  removes the old copy first for this reason). Copy such files once per run, or `rm` first.
- `slay -f name1 name2` takes several names and exits 0 when none is running.
- A resource manager that re-runs a parked client with `resmgr_msg_again()` gets that client's
  message loaded into `ctp->msg` again; the length to trust then is `MsgInfo(rcvid).srcmsglen`,
  not the `ctp->info.msglen` of the message being handled.

## AFL++ persistent mode under ASan: why sessions stopped (measured 2026-12-10)
- In persistent mode (the libFuzzer driver loops; the child stops itself with SIGSTOP between
  inputs), afl-fuzz sometimes saved a "hang" and a fuzzed child stayed behind (still a child of
  the fork server, seen with `pidin family`). Under ASan each holds ~1.8 GB; after 2-3 of them
  FreeMem fell to ~400 MB, the fork server's fork() failed (patch 6 retry loop in NANOSLEEP),
  it exited, and afl-fuzz stopped with "Unable to request new process from fork server (OOM?)".
- With `AFL_FUZZER_LOOPCOUNT=1` (one input per child) on the same target and seeds: no child
  left behind, no hangs saved, the session ran its full time, but far fewer inputs ran (records
  missed its planted bug in 60 s). afl-qnx keeps persistent mode and its watchdog kills a
  fork-server child that is STOPPED with unchanged CPU time in two looks 20 s apart.
- Why the stopped child is lost is not established (the fork server's waitpid with WUNTRACED is
  the suspect). SIGKILL does end a stopped process on this target (checked with `sleep`).
- `pidin family` columns: pid, name, ..., parent pid in the 5th field of its output here.

## Pulses from a client (verified 2026-12-11)
- A client can call `MsgSendPulse(fd, -1, code, value)` on the fd it got from `open()` on a
  resource manager's path. On this target it returned 0 for root (the driver's
  `pulse_attach()` handler ran) and -1 with `EPERM` for `qnxuser` (uid 1000), on a device
  with mode 0666. The cause of the refusal (which check) was not looked into.
