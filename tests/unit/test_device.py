from pathlib import Path

import pytest

from qtk import device
from qtk.errors import QtkError
from qtk.transport import RunResult

from .fakes import FakeTransport


def test_run_pushes_chmods_runs_and_cleans_up(tmp_path: Path) -> None:
    binary = tmp_path / "hello"
    binary.write_bytes(b"\x7fELF")
    fake = FakeTransport(responder=lambda cmd: RunResult(3 if "exit $rc" in cmd else 0))

    result = device.run(fake, binary, device.RunOptions(args=["a b"]))

    kinds = [c[0] for c in fake.calls]
    assert kinds == ["run", "push", "run", "run"]
    # The old copy is removed before pushing: QNX refuses to overwrite a recently-run binary.
    assert fake.calls[0][1] == "mkdir -p /tmp/qtk && rm -f /tmp/qtk/hello"
    assert fake.calls[1] == ("push", str(binary), "/tmp/qtk/hello")
    final = fake.calls[3][1]
    assert final.startswith("cd /tmp/qtk && /tmp/qtk/hello 'a b'")
    assert "rm -f /tmp/qtk/hello; exit $rc" in final
    assert fake.calls[3][2] == "stream"
    assert result.returncode == 3


def test_run_keep_and_env_and_cwd() -> None:
    line = device.build_run_command(
        "/tmp/qtk/t", device.RunOptions(env={"GCOV_PREFIX": "/tmp/c v"}, cwd="/data", keep=True)
    )
    assert line == "cd /data && GCOV_PREFIX='/tmp/c v' /tmp/qtk/t"


def test_run_rejects_bad_env_names() -> None:
    with pytest.raises(QtkError, match="invalid environment variable"):
        device.build_run_command("/x", device.RunOptions(env={"A;rm": "1"}))


def test_run_missing_binary(tmp_path: Path) -> None:
    with pytest.raises(QtkError, match="no such file"):
        device.run(FakeTransport(), tmp_path / "nope", device.RunOptions())


def test_run_reports_mkdir_failure(tmp_path: Path) -> None:
    binary = tmp_path / "b"
    binary.write_bytes(b"x")
    fake = FakeTransport(responder=lambda _c: RunResult(1, "", "read-only file system"))
    with pytest.raises(QtkError, match="read-only"):
        device.run(fake, binary, device.RunOptions())


def test_push_to_directory_keeps_name(tmp_path: Path) -> None:
    fake = FakeTransport()
    assert device.push(fake, tmp_path / "f.txt", "/data/") == "/data/f.txt"


def test_pull_into_directory_keeps_name(tmp_path: Path) -> None:
    fake = FakeTransport()
    assert device.pull(fake, "/var/log/x.log", tmp_path) == tmp_path / "x.log"
