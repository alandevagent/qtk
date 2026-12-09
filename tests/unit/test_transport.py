from qtk.target import Target
from qtk.transport import SshTransport, quote


def make(**kw: object) -> SshTransport:
    return SshTransport(Target(name="vm", host="10.0.0.2", **kw))  # type: ignore[arg-type]


def test_ssh_args_batch_mode_for_commands() -> None:
    args = make(port=2222, key="k").ssh_args("uname -a")
    assert args[:3] == ["ssh", "-p", "2222"]
    assert args[args.index("-i") : args.index("-i") + 2] == ["-i", "k"]
    assert "BatchMode=yes" in args
    assert args[-2:] == ["root@10.0.0.2", "uname -a"]


def test_interactive_shell_gets_a_tty_and_no_batch_mode() -> None:
    args = make().ssh_args(None, tty=True)
    assert "-t" in args
    assert "BatchMode=yes" not in args
    assert args[-1] == "root@10.0.0.2"


def test_extra_ssh_options_are_passed_through() -> None:
    args = make(ssh_options=("StrictHostKeyChecking=no",)).ssh_args("true")
    assert "StrictHostKeyChecking=no" in args


def test_scp_uses_capital_p_for_port_and_recursion_flag() -> None:
    t = make(port=2222)
    args = t.scp_args(["a.bin"], t.remote_path("/tmp/a.bin"), recursive=True)
    assert args[:3] == ["scp", "-P", "2222"]
    assert "-r" in args
    assert args[-2:] == ["a.bin", "root@10.0.0.2:/tmp/a.bin"]


def test_quote_protects_spaces_and_shell_characters() -> None:
    assert quote("a b", "$(x)", "ok") == "'a b' '$(x)' ok"
