# Demo video script — qtk (target: 2:40, hard limit 3:00)

**Setup before recording**
- VM running: `scripts/qnxvm.sh start`.
- One WSL terminal at the repo root with `source ~/qnx800/qnxsdp-env.sh` already done.
- Font 18 pt or larger, dark theme, window about 110 × 30.
- Run `scripts/demo.sh` once beforehand: it builds `build-plain/` (test, slog_hello) and
  `build/` (coverage). Then `cd examples/ringbuf`, where every command below runs.
- Record with the Windows Snipping Tool (screen recording) or OBS.
- Commands are shown in `code`; what you say is in quotes.

Every number shown is about our own example code. Don't show or comment on QNX's own
performance.

---

### 0:00–0:15 — Hook
**Screen:** README title in the browser, or the terminal with `qtk --help`.

"If you develop for QNX, you live in `scp`, `ssh`, `pidin` and `slog2info`. And measuring code
coverage of code running *on* the target is hard. qtk is one host command that does all of it
over SSH."

### 0:15–0:35 — Target and run
```
qtk target check
qtk run build-plain/test_ringbuf --quick ; echo "exit $?"
```
"qtk copies the binary to the QNX 8.0 target, runs it, and exits with the program's own exit
code, so it drops straight into scripts and CI."

### 0:35–1:00 — QNX message passing
```
qtk ps sshd
qtk ps --blocked
```
"`ps` groups `pidin` threads into processes. `--blocked` is QNX-specific: it turns SEND and REPLY
states into who-is-waiting-on-whom. Here the shell is waiting for a reply from the serial
driver."

### 1:00–1:20 — Logs
Split the screen. On the right:
```
qtk logs -f --buffer qtk_test
```
On the left:
```
qtk run build-plain/slog_hello "hello from the demo"
```
"The slog2 system log, parsed and followed live. Filter by severity, regex, buffer or process,
or add `--json`."

### 1:20–1:35 — Bug report
```
qtk bugreport -o report.zip
```
"One zip with processes, logs, system info, and the core files that `dumper` wrote. qtk reads
dumper's own command line to find them."

### 1:35–2:25 — Coverage (the main part)
```
make COVERAGE=1
qtk cov run --reset build/test_ringbuf --quick
qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90 ; echo "exit $?"
```
"Coverage on QNX has two snags. `qcc` rejects `--coverage`, and the program tries to write its
data to my build folder, which doesn't exist on the target. `qtk cov run` reads those paths out
of the binary, points QNX's gcov runtime at `/tmp`, and brings the data home.

With only the quick tests we're at 75%, and the gate fails with exit 1."

```
qtk cov run build/test_ringbuf
qtk cov report --build-dir build --exclude '.*test_.*' --fail-under 90 --html build/coverage
```
"Run the full suite. The counts add up on the target, we're at 96%, and the gate passes."

**Screen:** open `build/coverage/index.html` and scroll to a red (not covered) line.

### 2:25–2:40 — Close
**Screen:** README "Why this is QNX-specific", then the repo page.

"qtk is open source under Apache-2.0. It has unit tests in CI, end-to-end tests against a real
QNX 8.0 target, and a codelab. Links are in the description."

---

**YouTube description:** one line from the elevator pitch, then the repo URL and the codelab link.
Visibility: Public or Unlisted, whichever the Devpost rules require.
