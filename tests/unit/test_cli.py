import json
from pathlib import Path

import pytest

from qtk.cli import main
from qtk.target import Target, TargetStore
from qtk.transport import RunResult

from .fakes import FakeTransport


@pytest.fixture
def store(tmp_path: Path) -> TargetStore:
    s = TargetStore(path=tmp_path / "targets.toml")
    s.add(Target("vm", "10.0.0.2"))
    return s


def test_target_add_and_list_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = TargetStore(path=tmp_path / "targets.toml")
    assert main(["target", "add", "vm", "10.0.0.2", "-p", "2222"], store=s) == 0
    assert (tmp_path / "targets.toml").exists()
    capsys.readouterr()
    assert main(["target", "list", "--json"], store=s) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == [
        {
            "name": "vm",
            "host": "10.0.0.2",
            "user": "root",
            "port": 2222,
            "key": None,
            "ssh_options": [],
            "default": True,
        }
    ]


def test_run_returns_the_target_exit_code(store: TargetStore, tmp_path: Path) -> None:
    binary = tmp_path / "t"
    binary.write_bytes(b"x")
    fake = FakeTransport(responder=lambda cmd: RunResult(7 if "exit $rc" in cmd else 0))
    code = main(
        ["run", "-e", "A=1", str(binary), "--flag"], store=store, transport_factory=lambda _t: fake
    )
    assert code == 7
    assert "A=1 /tmp/qtk/t --flag" in fake.calls[-1][1]


def test_run_json_captures_output(
    store: TargetStore, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    binary = tmp_path / "t"
    binary.write_bytes(b"x")
    fake = FakeTransport(responder=lambda cmd: RunResult(0, "hi\n" if "exit $rc" in cmd else ""))
    assert main(["run", "--json", str(binary)], store=store, transport_factory=lambda _t: fake) == 0
    assert json.loads(capsys.readouterr().out) == {"exit_code": 0, "stdout": "hi\n", "stderr": ""}
    assert fake.calls[-1][2] == "capture"


def test_user_errors_are_one_line_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = TargetStore(path=tmp_path / "t.toml")
    assert main(["shell"], store=empty) == 1
    err = capsys.readouterr().err
    assert err.startswith("qtk: error: no target configured")
    assert "Traceback" not in err


def test_bad_env_flag(
    store: TargetStore, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    binary = tmp_path / "t"
    binary.write_bytes(b"x")
    assert (
        main(
            ["run", "-e", "NOEQUALS", str(binary)],
            store=store,
            transport_factory=lambda _t: FakeTransport(),
        )
        == 1
    )
    assert "NAME=VALUE" in capsys.readouterr().err
