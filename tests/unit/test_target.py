from pathlib import Path

import pytest

from qtk.errors import QtkError
from qtk.target import Target, TargetStore


def test_missing_file_gives_empty_store(tmp_path: Path) -> None:
    store = TargetStore.load(tmp_path / "none.toml")
    assert store.targets == {}
    assert store.default is None


def test_round_trip_keeps_every_field(tmp_path: Path) -> None:
    path = tmp_path / "qtk" / "targets.toml"
    store = TargetStore.load(path)
    store.add(Target("vm", "192.168.122.5", key='C:\\keys\\id "x"', ssh_options=("A=b",)))
    store.add(Target("pi", "pi.local", user="qnxuser", port=2222))
    store.save()

    loaded = TargetStore.load(path)
    assert loaded.default == "vm"
    assert loaded.targets["vm"] == store.targets["vm"]
    assert loaded.targets["pi"].port == 2222


def test_first_target_becomes_default_and_remove_moves_it(tmp_path: Path) -> None:
    store = TargetStore(path=tmp_path / "t.toml")
    store.add(Target("a", "h1"))
    store.add(Target("b", "h2"))
    assert store.default == "a"
    store.remove("a")
    assert store.default == "b"


def test_resolve_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = TargetStore(path=tmp_path / "t.toml")
    store.add(Target("a", "h1"))
    store.add(Target("b", "h2"))
    assert store.resolve().name == "a"
    monkeypatch.setenv("QTK_TARGET", "b")
    assert store.resolve().name == "b"
    assert store.resolve("a").name == "a"


def test_resolve_without_targets_explains_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(QtkError, match="qtk target add"):
        TargetStore(path=tmp_path / "t.toml").resolve()


@pytest.mark.parametrize("name", ["bad name", "a.b", ""])
def test_rejects_names_that_break_toml_tables(tmp_path: Path, name: str) -> None:
    with pytest.raises(QtkError, match="invalid target name"):
        TargetStore(path=tmp_path / "t.toml").add(Target(name, "h"))


def test_bad_file_is_a_user_error(tmp_path: Path) -> None:
    path = tmp_path / "t.toml"
    path.write_text("[targets.vm]\nport = 22\n", encoding="utf-8")
    with pytest.raises(QtkError, match="needs a host"):
        TargetStore.load(path)


@pytest.mark.parametrize(
    ("host", "user"),
    [("-oProxyCommand=touch x", "root"), ("vm", "-oProxyCommand=x"), ("a b", "root")],
)
def test_rejects_hosts_and_users_ssh_would_read_as_options(host: str, user: str) -> None:
    with pytest.raises(QtkError, match=r"invalid (host|user)"):
        Target("vm", host, user=user)


@pytest.mark.parametrize("host", ["qnxvm", "192.168.122.242", "fe80::1%eth0", "[::1]", "my-vm.lan"])
def test_accepts_real_hosts(host: str) -> None:
    assert Target("vm", host).host == host
