"""qtk forward / reverse: ssh -L/-R specs, validation, and how the tunnel ends."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qtk.cli import main
from qtk.target import Target, TargetStore
from qtk.transport import SshTransport
from tests.unit.fakes import FakeTransport


@pytest.fixture
def store(tmp_path: Path) -> TargetStore:
    s = TargetStore(path=tmp_path / "targets.toml")
    s.add(Target("vm", "10.0.0.2"))
    return s


def test_forward_args_hold_a_tunnel_only() -> None:
    args = SshTransport(Target("vm", "10.0.0.2", port=2222)).forward_args("-L", "a:1:b:2")
    assert args[:3] == ["ssh", "-p", "2222"]
    assert "ExitOnForwardFailure=yes" in args and "BatchMode=yes" in args
    assert args[-4:] == ["-N", "-L", "a:1:b:2", "root@10.0.0.2"]


@pytest.mark.parametrize(
    ("argv", "flag", "spec"),
    [
        (["forward", "8080", "80"], "-L", "127.0.0.1:8080:127.0.0.1:80"),
        (["forward", "0.0.0.0:2345", "10.0.0.9:2345"], "-L", "0.0.0.0:2345:10.0.0.9:2345"),
        (["reverse", "9000", "localhost:8000"], "-R", "127.0.0.1:9000:localhost:8000"),
    ],
)
def test_specs(store: TargetStore, argv: list[str], flag: str, spec: str) -> None:
    fake = FakeTransport()
    assert main(argv, store=store, transport_factory=lambda _t: fake) == 0
    assert fake.calls == [("forward", flag, spec)]


@pytest.mark.parametrize(
    ("endpoints", "error"),
    [
        (["70000", "80"], "not a port number"),
        (["8080", "--", "-oProxyCommand=x:80"], "not a host name"),
        (["8080", "a b:80"], "not a host name"),
        (["x", "80"], "not a port number"),
    ],
)
def test_bad_endpoints_are_refused(
    store: TargetStore, capsys: pytest.CaptureFixture[str], endpoints: list[str], error: str
) -> None:
    fake = FakeTransport()
    assert main(["forward", *endpoints], store=store, transport_factory=lambda _t: fake) == 1
    assert error in capsys.readouterr().err
    assert fake.calls == []


def test_ctrl_c_is_a_clean_end_and_ssh_failure_is_an_error(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    class Interrupted(FakeTransport):
        def forward(self, flag: str, spec: str) -> int:
            raise KeyboardInterrupt

    class Busy(FakeTransport):
        def forward(self, flag: str, spec: str) -> int:
            return 255

    assert (
        main(["forward", "8080", "80"], store=store, transport_factory=lambda _t: Interrupted())
        == 0
    )
    assert main(["forward", "8080", "80"], store=store, transport_factory=lambda _t: Busy()) == 1
    assert "exit code 255" in capsys.readouterr().err


def test_json_announces_the_tunnel(store: TargetStore, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            ["reverse", "--json", "9000", "8000"],
            store=store,
            transport_factory=lambda _t: FakeTransport(),
        )
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert data == {
        "direction": "reverse",
        "listen": ["127.0.0.1", 9000],
        "to": ["127.0.0.1", 8000],
        "target": "vm",
    }
