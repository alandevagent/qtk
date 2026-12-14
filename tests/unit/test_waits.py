"""Deadlock detection, against a pidin listing captured from QNX 8.0 while
examples/deadlock was running (tests/fixtures/pidin_deadlock.txt)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from qtk.cli import main
from qtk.parsers import ThreadInfo, parse_pidin
from qtk.target import Target, TargetStore
from qtk.transport import RunResult
from qtk.waits import confirmed, find_deadlocks, find_waits

from .fakes import FakeTransport

FIXTURES = Path(__file__).parent.parent / "fixtures"
DEADLOCKED = (FIXTURES / "pidin_deadlock.txt").read_text(encoding="utf-8")
HEALTHY = (FIXTURES / "pidin_qtk.txt").read_text(encoding="utf-8")

SERVER, CLIENT, ABBA = 102031382, 102043674, 102035480


def thread(pid: int, tid: int, state: str, blocked: str = "", name: str = "") -> ThreadInfo:
    return ThreadInfo(pid, tid, 1, 0, 10, "RR", state, blocked, str(tid), name or f"p{pid}", "")


@pytest.fixture
def store(tmp_path: Path) -> TargetStore:
    s = TargetStore(path=tmp_path / "targets.toml")
    s.add(Target("vm", "10.0.0.2"))
    return s


# -- what pidin prints ------------------------------------------------------------------


def test_mutex_blocked_thread_names_the_holding_thread() -> None:
    by_key = {(t.pid, t.tid): t for t in parse_pidin(DEADLOCKED)}
    assert by_key[(ABBA, 1)].blocked_on == "(0x20ccd3e010) 102035480-02"
    assert by_key[(ABBA, 1)].mutex_owner == (ABBA, 2)
    assert by_key[(ABBA, 2)].mutex_owner == (ABBA, 1)
    assert by_key[(SERVER, 1)].mutex_owner is None
    assert by_key[(SERVER, 1)].blocked_on_pid == CLIENT


def test_waits_cover_message_passing_and_mutexes() -> None:
    kinds = {
        (w.thread.pid, w.thread.state, w.on_pid, w.on_tid)
        for w in find_waits(parse_pidin(DEADLOCKED))
    }
    assert (SERVER, "SEND", CLIENT, None) in kinds
    assert (CLIENT, "REPLY", SERVER, None) in kinds
    assert (ABBA, "MUTEX", ABBA, 2) in kinds


# -- deadlocks --------------------------------------------------------------------------


def test_real_listing_has_the_message_deadlock_and_the_mutex_deadlock() -> None:
    found = find_deadlocks(parse_pidin(DEADLOCKED))
    assert [d.certain for d in found] == [True, True]
    message, mutex = found
    assert [(w.thread.name, w.thread.state) for w in message.cycle] == [
        ("deadlock_server", "SEND"),
        ("deadlock_client", "REPLY"),
    ]
    assert [(w.thread.pid, w.thread.tid, w.on_tid) for w in mutex.cycle] == [
        (ABBA, 1, 2),
        (ABBA, 2, 1),
    ]


def test_ordinary_waits_on_a_healthy_target_are_not_deadlocks() -> None:
    threads = parse_pidin(HEALTHY)
    assert find_waits(threads)  # ksh waits for the serial driver, for one
    assert find_deadlocks(threads) == []


def test_a_server_with_a_free_thread_gives_a_send_cycle_not_a_deadlock() -> None:
    threads = [
        thread(10, 1, "REPLY", "20", "client"),
        thread(20, 1, "SEND", "10", "server"),
        thread(20, 2, "RECEIVE", "1", "server"),
    ]
    (cycle,) = find_deadlocks(threads)
    assert cycle.certain is False
    assert [w.thread.pid for w in cycle.cycle] == [10, 20]
    assert cycle.free_threads == {10: 0, 20: 1}


def test_a_thread_waiting_on_a_deadlocked_process_is_listed_behind_it() -> None:
    threads = [
        thread(10, 1, "REPLY", "20"),
        thread(20, 1, "SEND", "10"),
        thread(30, 1, "REPLY", "20", "victim"),
    ]
    (deadlock,) = find_deadlocks(threads)
    assert deadlock.certain
    assert {w.thread.pid for w in deadlock.cycle} == {10, 20}
    assert [w.thread.name for w in deadlock.behind] == ["victim"]


def test_three_processes_and_a_mutex_in_one_cycle() -> None:
    threads = [
        thread(10, 1, "SEND", "20"),
        thread(20, 1, "MUTEX", "(0x1000) 20-02"),
        thread(20, 2, "REPLY", "30"),
        thread(30, 1, "SEND", "10"),
    ]
    (deadlock,) = find_deadlocks(threads)
    assert deadlock.certain
    assert [w.key for w in deadlock.cycle] == [(10, 1), (20, 2), (30, 1)]
    assert [w.key for w in deadlock.behind] == [(20, 1)]  # waits for the mutex 20/2 holds


def test_a_chain_that_ends_in_a_running_server_is_not_a_deadlock() -> None:
    threads = [
        thread(10, 1, "REPLY", "20"),
        thread(20, 1, "REPLY", "30"),
        thread(30, 1, "RUNNING"),
        thread(40, 1, "MUTEX", "(0x1000) 40-02"),
        thread(40, 2, "NANOSLEEP"),
        thread(50, 1, "REPLY", "99999"),  # a server that is not in the listing
    ]
    assert find_deadlocks(threads) == []


def test_only_findings_that_a_second_listing_still_shows_are_kept() -> None:
    first = find_deadlocks(parse_pidin(DEADLOCKED))
    assert confirmed(first, first) == first
    later = [
        replace(t, state="RECEIVE", blocked_on="1") if t.pid == SERVER else t
        for t in parse_pidin(DEADLOCKED)
    ]
    kept = confirmed(first, find_deadlocks(later))
    assert [d.cycle[0].thread.pid for d in kept] == [ABBA]


# -- qtk ps --blocked -------------------------------------------------------------------


def test_ps_blocked_reports_both_deadlocks(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=lambda _c: RunResult(0, DEADLOCKED))
    assert main(["ps", "--blocked"], store=store, transport_factory=lambda _t: fake) == 0
    out = capsys.readouterr().out
    assert f"deadlock_server ({SERVER}/1) SEND: sending to deadlock_client ({CLIENT})" in out
    assert f"mutex_abba ({ABBA}/1) MUTEX: waiting for a mutex held by mutex_abba ({ABBA}/2)" in out
    assert (
        f"DEADLOCK: deadlock_server ({SERVER}/1) -> deadlock_client ({CLIENT}/1) "
        f"-> deadlock_server ({SERVER}/1)"
    ) in out
    assert (
        f"DEADLOCK: mutex_abba ({ABBA}/1) -> mutex_abba ({ABBA}/2) -> mutex_abba ({ABBA}/1)" in out
    )
    assert "each thread holds a mutex the next one waits for" in out
    assert len(fake.calls) == 2  # the second listing confirms the first


def test_ps_fail_on_deadlock_exits_1_and_json_lists_the_cycle(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=lambda _c: RunResult(0, DEADLOCKED))
    args = ["ps", "--fail-on-deadlock", "--json", "deadlock_"]
    assert main(args, store=store, transport_factory=lambda _t: fake) == 1
    data = json.loads(capsys.readouterr().out)
    assert {w["name"] for w in data["waits"]} == {"deadlock_server", "deadlock_client"}
    (deadlock,) = data["deadlocks"]  # the name filter leaves the mutex one out
    assert deadlock["kind"] == "deadlock"
    assert [w["server_name"] for w in deadlock["cycle"]] == ["deadlock_client", "deadlock_server"]


def test_ps_fail_on_deadlock_passes_on_a_healthy_target(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeTransport(responder=lambda _c: RunResult(0, HEALTHY))
    assert main(["ps", "--fail-on-deadlock"], store=store, transport_factory=lambda _t: fake) == 0
    assert "DEADLOCK" not in capsys.readouterr().out
    assert len(fake.calls) == 1  # nothing to confirm


def test_ps_blocked_drops_a_cycle_the_second_listing_does_not_show(
    store: TargetStore, capsys: pytest.CaptureFixture[str]
) -> None:
    listings = iter([DEADLOCKED, HEALTHY])
    fake = FakeTransport(responder=lambda _c: RunResult(0, next(listings)))
    args = ["ps", "--fail-on-deadlock"]
    assert main(args, store=store, transport_factory=lambda _t: fake) == 0
    assert "DEADLOCK" not in capsys.readouterr().out
