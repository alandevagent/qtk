"""Who waits on whom on a QNX target, and which of those waits can never end.

Everything here is worked out from the thread states `pidin` prints (real output is in
tests/fixtures/pidin_deadlock.txt):

- a SEND- or REPLY-blocked thread names the *process* it waits on (QNX message passing);
- a MUTEX-blocked thread names the *thread* that holds the mutex.

A deadlock is a set of threads in which every thread waits for something only that set could
give. Message passing makes one case uncertain: `pidin` does not say which thread of a server
owes a reply, so a cycle through a process that still has other threads is reported as a send
cycle (a possible deadlock), not as a deadlock.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from qtk.parsers import MESSAGE_STATES, ThreadInfo

ThreadKey = tuple[int, int]  # (pid, tid)
# A node of a wait graph: a process id or a thread.
K = TypeVar("K", int, ThreadKey)


@dataclass(frozen=True)
class Wait:
    """One blocked thread and what it waits on."""

    thread: ThreadInfo
    on_pid: int
    on_tid: int | None  # the thread holding the mutex; None for message passing

    @property
    def key(self) -> ThreadKey:
        return (self.thread.pid, self.thread.tid)

    def to_dict(self, names: dict[int, str]) -> dict[str, Any]:
        row: dict[str, Any] = {
            "pid": self.thread.pid,
            "tid": self.thread.tid,
            "name": self.thread.name,
            "state": self.thread.state,
        }
        other = names.get(self.on_pid, "?")
        if self.on_tid is None:
            row.update(server_pid=self.on_pid, server_name=other)
        else:
            row.update(holder_pid=self.on_pid, holder_tid=self.on_tid, holder_name=other)
        return row


@dataclass(frozen=True)
class Deadlock:
    """A cycle of waits: each entry waits on the next, the last on the first."""

    certain: bool
    cycle: tuple[Wait, ...]
    # Certain only: other threads that wait on the cycle and so are stuck as well.
    behind: tuple[Wait, ...] = ()
    # Send cycles only: pid -> threads of that process that are not part of the cycle.
    free_threads: dict[int, int] = field(default_factory=dict, compare=False, hash=False)

    @property
    def signature(self) -> frozenset[tuple[int, int, str, str]]:
        """Identifies the same cycle in a later listing."""
        return frozenset(
            (w.thread.pid, w.thread.tid, w.thread.state, w.thread.blocked_on) for w in self.cycle
        )

    @property
    def pids(self) -> set[int]:
        return {w.thread.pid for w in self.cycle}

    def to_dict(self, names: dict[int, str]) -> dict[str, Any]:
        return {
            "certain": self.certain,
            "kind": "deadlock" if self.certain else "send cycle",
            "cycle": [w.to_dict(names) for w in self.cycle],
            "behind": [w.to_dict(names) for w in self.behind],
            "free_threads": {str(pid): n for pid, n in sorted(self.free_threads.items())},
        }


def find_waits(threads: Iterable[ThreadInfo]) -> list[Wait]:
    """The threads blocked on another process (SEND/REPLY) or on a mutex holder (MUTEX)."""
    found: list[Wait] = []
    for t in threads:
        server = t.blocked_on_pid
        if server is not None:
            found.append(Wait(t, server, None))
            continue
        owner = t.mutex_owner
        if owner is not None:
            found.append(Wait(t, owner[0], owner[1]))
    return found


def find_deadlocks(threads: list[ThreadInfo]) -> list[Deadlock]:
    """Deadlocks first, then send cycles that are not already part of a deadlock."""
    waits = {w.key: w for w in find_waits(threads)}
    members: dict[int, list[ThreadKey]] = {}
    for t in threads:
        members.setdefault(t.pid, []).append((t.pid, t.tid))

    stuck = _stuck_threads(waits, members)

    def stuck_next(key: ThreadKey) -> list[ThreadKey]:
        wait = waits[key]
        if wait.on_tid is not None:
            return [(wait.on_pid, wait.on_tid)]
        return members[wait.on_pid]

    groups = _cyclic_groups(sorted(stuck), stuck_next)
    in_a_cycle = {key for group in groups for key in group}
    found: list[Deadlock] = []
    for group in groups:
        path = _cycle_through(min(group), stuck_next, frozenset(group))
        on_path = set(path)
        behind = tuple(
            waits[k]
            for k in sorted(stuck)
            if k not in on_path
            and (k in group or (k not in in_a_cycle and _reaches(k, group, stuck_next)))
        )
        found.append(Deadlock(True, tuple(waits[k] for k in path), behind))

    found.extend(_send_cycles(waits, members, {pid for d in found for pid in d.pids}))
    return found


def confirmed(first: list[Deadlock], second: list[Deadlock]) -> list[Deadlock]:
    """The findings of one listing that a later listing shows unchanged.

    `pidin` does not stop the system while it reads thread states, so a single listing can
    show a cycle that never existed at one moment.
    """
    still = {d.signature for d in second}
    return [d for d in first if d.signature in still]


def _stuck_threads(
    waits: dict[ThreadKey, Wait], members: dict[int, list[ThreadKey]]
) -> set[ThreadKey]:
    """The largest set of waiting threads in which each waits only on the set itself."""
    stuck = set(waits)
    changed = True
    while changed:
        changed = False
        for key in sorted(stuck):
            wait = waits[key]
            if wait.on_tid is not None:
                held = (wait.on_pid, wait.on_tid) in stuck
            else:
                # Any thread of the server that is not stuck could still receive or reply.
                server = members.get(wait.on_pid, [])
                held = bool(server) and all(m in stuck for m in server)
            if not held:
                stuck.discard(key)
                changed = True
    return stuck


def _send_cycles(
    waits: dict[ThreadKey, Wait], members: dict[int, list[ThreadKey]], reported: set[int]
) -> list[Deadlock]:
    """Cycles of processes waiting on each other by message, where some thread is still free."""
    senders: dict[int, list[Wait]] = {}
    for wait in waits.values():
        if wait.thread.state in MESSAGE_STATES:
            senders.setdefault(wait.thread.pid, []).append(wait)

    def next_pids(pid: int) -> list[int]:
        return sorted({w.on_pid for w in senders.get(pid, [])})

    found: list[Deadlock] = []
    for group in _cyclic_groups(sorted(senders), next_pids):
        if set(group) <= reported:
            continue
        pids = _cycle_through(min(group), next_pids, frozenset(group))
        cycle = tuple(
            next(w for w in senders[pid] if w.on_pid == pids[(i + 1) % len(pids)])
            for i, pid in enumerate(pids)
        )
        used = {w.key for w in cycle}
        free = {pid: sum(1 for m in members.get(pid, []) if m not in used) for pid in pids}
        found.append(Deadlock(False, cycle, (), free))
    return found


def _cyclic_groups(nodes: list[K], successors: Callable[[K], list[K]]) -> list[list[K]]:
    """Strongly connected groups of `nodes` that contain a cycle (Tarjan's algorithm)."""
    known = set(nodes)
    index: dict[K, int] = {}
    low: dict[K, int] = {}
    stack: list[K] = []
    on_stack: set[K] = set()
    groups: list[list[K]] = []

    for root in nodes:
        if root in index:
            continue
        index[root] = low[root] = len(index)
        stack.append(root)
        on_stack.add(root)
        work: list[tuple[K, list[K]]] = [(root, [n for n in successors(root) if n in known])]
        while work:
            node, todo = work[-1]
            if todo:
                nxt = todo.pop()
                if nxt not in index:
                    index[nxt] = low[nxt] = len(index)
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, [n for n in successors(nxt) if n in known]))
                elif nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                group: list[K] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    group.append(member)
                    if member == node:
                        break
                if len(group) > 1 or node in successors(node):
                    groups.append(sorted(group))
    return groups


def _cycle_through(start: K, successors: Callable[[K], list[K]], inside: frozenset[K]) -> list[K]:
    """The shortest path from `start` back to itself that stays within `inside`."""
    parent: dict[K, K] = {}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for nxt in successors(node):
            if nxt == start:
                path = [node]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                return path[::-1]
            if nxt in inside and nxt not in parent:
                parent[nxt] = node
                queue.append(nxt)
    return [start]


def _reaches(start: K, goal: Iterable[K], successors: Callable[[K], list[K]]) -> bool:
    targets = set(goal)
    seen = {start}
    queue = deque([start])
    while queue:
        for nxt in successors(queue.popleft()):
            if nxt in targets:
                return True
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return False
