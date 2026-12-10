"""qtk fuzz against a fuzzer_stats and an ASan replay captured from ringdev on QNX 8.0."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from qtk import fuzz
from qtk.cli import main
from qtk.errors import QtkError
from qtk.target import Target, TargetStore
from qtk.transport import RunResult
from tests.unit.fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + b">\x00"
STATS = (FIXTURES / "afl_fuzzer_stats.txt").read_text(encoding="utf-8")
REPLAY = (FIXTURES / "asan_ringdev_devctl.txt").read_text(encoding="utf-8")
CRASHES = ["id_000000,sig_06,src_000000,op_havoc", "id_000001,sig_06,src_000000,op_havoc"]


def fake_addr2line(args: list[str]) -> subprocess.CompletedProcess[str]:
    names = {"0xa27f": "io_devctl\nringdev.c:127", "0x5dc5": "serve\nrmfuzz.c:72"}
    out = "\n".join(names.get(a, "??\n??:0") for a in args[5:])
    return subprocess.CompletedProcess(args, 0, out + "\n", "")


def files(tmp_path: Path, *, asan: bool = True) -> tuple[Path, Path, Path]:
    binary = tmp_path / "fuzz_ringdev"
    binary.write_bytes(ELF + (b"libasan.so.8\x00" if asan else b""))
    afl = tmp_path / "afl-fuzz"
    afl.write_bytes(ELF)
    seeds = tmp_path / "seeds"
    seeds.mkdir()
    (seeds / "a").write_bytes(b"\x02\x05\x00hello")
    return binary, afl, seeds


def sdk_libs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lib = tmp_path / "target" / "x86_64" / "lib"
    lib.mkdir(parents=True)
    (lib / "libasan.so.8").write_bytes(b"a" * 100)
    monkeypatch.setenv("QNX_TARGET", str(tmp_path / "target"))


def campaign(
    *, stats: str = STATS, crashes: tuple[str, ...] = (), replay: str = ""
) -> FakeTransport:
    def responder(cmd: str) -> RunResult:
        if cmd.startswith("cat ") and cmd.endswith("fuzzer_stats"):
            return RunResult(0 if stats else 1, stats)
        if cmd.startswith("tail "):
            return RunResult(0, "[-] PROGRAM ABORT : No instrumentation detected\n")
        if "pull/crashes/" in cmd:
            return RunResult(1, "", replay)
        return RunResult(1 if cmd.startswith("ls") else 0)

    def on_pull(_remote: str, local: Path) -> None:
        (local / "crashes").mkdir(parents=True)
        (local / "hangs").mkdir()
        (local / "fuzzer_stats").write_text(stats)
        for name in crashes:
            (local / "crashes" / name).write_bytes(b"x")

    return FakeTransport(responder=responder, on_pull=on_pull)


def test_parse_real_stats() -> None:
    stats = fuzz.parse_stats(STATS)
    assert stats["corpus_count"] == "103" and stats["saved_crashes"] == "12"
    assert stats["command_line"].endswith("-- ./fuzz_ringdev")
    assert stats["target_mode"] == "persistent shmem_testcase deferred"


@pytest.mark.parametrize(
    ("name", "sig"),
    [("id_000000,sig_06,src_000000", "6"), ("id:000003,sig:11,op:havoc", "11"), ("id_1,x", "")],
)
def test_signal_of(name: str, sig: str) -> None:
    assert fuzz.signal_of(name) == sig


def test_asan_campaign_groups_replayed_crashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk_libs(tmp_path, monkeypatch)
    binary, afl, seeds = files(tmp_path)
    fake = campaign(crashes=tuple(CRASHES), replay=REPLAY)
    out = tmp_path / "out"
    result = fuzz.run(
        fake,
        binary,
        afl,
        out,
        fuzz.FuzzOptions(seconds=60, seeds=seeds),
        runner=fake_addr2line,
        addr2line="python",
    )
    pushes = [c[2] for c in fake.calls if c[0] == "push"]
    assert "/tmp/qtk/lib/libasan.so.8" in pushes
    assert any(p.endswith("/afl-fuzz") for p in pushes) and any(p.endswith("/in") for p in pushes)
    fuzz_cmd = next(c[1] for c in fake.calls if "./afl-fuzz" in c[1])
    assert "on -ad env AFL_NO_UI=1" in fuzz_cmd and "LD_LIBRARY_PATH=/tmp/qtk/lib" in fuzz_cmd
    assert "-V 60 -- ./fuzz_ringdev > fuzz.log" in fuzz_cmd
    replays = [c[1] for c in fake.calls if "pull/crashes/" in c[1]]
    assert len(replays) == 2 and all("ulimit -c 0" in r and "on -ad" in r for r in replays)
    assert not result.passed and result.crashes == CRASHES
    [group] = result.groups
    assert group.kind == "AddressSanitizer: global-buffer-overflow WRITE"
    assert group.where == "io_devctl (ringdev.c:127)"
    assert group.inputs == CRASHES and group.stack[0] == "libasan.so.8+0x2833d"
    [case] = result.junit_cases()
    assert case.status == "failed" and case.name.endswith("at io_devctl (ringdev.c:127)")


def test_clean_plain_campaign_passes(tmp_path: Path) -> None:
    binary, afl, _ = files(tmp_path, asan=False)
    fake = campaign()
    result = fuzz.run(fake, binary, afl, tmp_path / "out", fuzz.FuzzOptions(seconds=5))
    fuzz_cmd = next(c[1] for c in fake.calls if "./afl-fuzz" in c[1])
    assert "on -ad" not in fuzz_cmd and "LD_LIBRARY_PATH" not in fuzz_cmd
    assert any("echo >" in c[1] for c in fake.calls if c[0] == "run")  # a seed made up
    assert result.passed and result.groups == [] and result.notes == []
    [case] = result.junit_cases()
    assert case.status == "passed" and case.name == "no crashes in 60 s"


def test_plain_crash_that_does_not_reproduce(tmp_path: Path) -> None:
    binary, afl, _ = files(tmp_path, asan=False)
    fake = campaign(crashes=(CRASHES[0],))
    fake.responder = lambda cmd: (
        RunResult(0, STATS) if cmd.startswith("cat ") else RunResult(0, "", "")
    )
    result = fuzz.run(fake, binary, afl, tmp_path / "out", fuzz.FuzzOptions(replay=0))
    assert result.groups == [] and "replayed 0 of 1 crashes (--replay)" in result.notes
    assert "build the target with ASan" in result.notes[-1]
    assert result.junit_cases()[-1].name == "crashes not replayed"
    result = fuzz.run(fake, binary, afl, tmp_path / "out2", fuzz.FuzzOptions())
    assert result.groups[0].kind == "signal 6 (did not crash when replayed)"


def test_fuzzer_that_never_started(tmp_path: Path) -> None:
    binary, afl, _ = files(tmp_path, asan=False)
    with pytest.raises(QtkError, match="No instrumentation detected"):
        fuzz.run(campaign(stats=""), binary, afl, tmp_path / "out", fuzz.FuzzOptions())


def test_refusals(tmp_path: Path) -> None:
    binary, afl, _ = files(tmp_path, asan=False)
    full = tmp_path / "full"
    full.mkdir()
    (full / "old").write_text("x")
    with pytest.raises(QtkError, match="not empty"):
        fuzz.run(FakeTransport(), binary, afl, full, fuzz.FuzzOptions())
    with pytest.raises(QtkError, match="no such afl-fuzz"):
        fuzz.run(FakeTransport(), binary, tmp_path / "nope", tmp_path / "o", fuzz.FuzzOptions())
    with pytest.raises(QtkError, match="no such seed folder"):
        options = fuzz.FuzzOptions(seeds=tmp_path / "nope")
        fuzz.run(FakeTransport(), binary, afl, tmp_path / "o", options)


def test_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = TargetStore(path=tmp_path / "targets.toml")
    store.add(Target("vm", "10.0.0.2"))
    binary, afl, seeds = files(tmp_path, asan=False)
    monkeypatch.delenv("QTK_AFL_FUZZ", raising=False)
    assert main(["fuzz", str(binary)], store=store, transport_factory=lambda _t: campaign()) == 1
    assert "--afl-fuzz" in capsys.readouterr().err

    monkeypatch.setenv("QTK_AFL_FUZZ", str(afl))
    out = tmp_path / "res"
    argv = ["fuzz", str(binary), "--seeds", str(seeds), "--time", "30", "-o", str(out)]
    assert main(argv, store=store, transport_factory=lambda _t: campaign()) == 0
    text = capsys.readouterr().out
    assert "run_time 60" in text and "execs_done" not in text and "PASSED: no crashes" in text

    argv = ["fuzz", "--json", str(binary), "-o", str(tmp_path / "res2")]
    assert main(argv, store=store, transport_factory=lambda _t: campaign()) == 0
    assert json.loads(capsys.readouterr().out)["stats"]["edges_found"] == "139"
    with pytest.raises(SystemExit):
        main(["fuzz", str(binary), "--time", "0"], store=store)


def test_session_that_loses_its_fork_server_at_the_start_is_restarted(tmp_path: Path) -> None:
    binary, afl, _ = files(tmp_path, asan=False)
    fake = campaign()
    starts: list[str] = []
    early = STATS.replace("run_time          : 60", "run_time          : 0")

    def responder(cmd: str) -> RunResult:
        if "./afl-fuzz" in cmd:
            starts.append(cmd)
        if cmd.startswith("cat "):
            return RunResult(0, early if len(starts) == 1 else STATS)
        if cmd.startswith("grep -c "):
            assert "fork server" in cmd
            return RunResult(0, "1\n")
        return RunResult(0)

    fake.responder = responder
    result = fuzz.run(fake, binary, afl, tmp_path / "out", fuzz.FuzzOptions())
    assert len(starts) == 2 and result.stats["run_time"] == "60"
    assert any(c[1].startswith("rm -rf ") and c[1].endswith("/out") for c in fake.calls)
    assert result.notes == ["afl-fuzz lost its fork server at the start; started again"]
