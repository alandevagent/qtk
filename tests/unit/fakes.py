"""A recording Transport so unit tests never need a QNX target."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from qtk.target import Target
from qtk.transport import RunResult

Responder = Callable[[str], RunResult]


@dataclass
class FakeTransport:
    target: Target = field(default_factory=lambda: Target(name="fake", host="10.0.0.2"))
    responder: Responder = field(default=lambda _cmd: RunResult(0))
    calls: list[tuple[str, ...]] = field(default_factory=list)
    on_pull: Callable[[str, Path], None] | None = None

    def run(self, command: str, *, stream: bool = False, timeout: float | None = None) -> RunResult:
        self.calls.append(("run", command, "stream" if stream else "capture"))
        return self.responder(command)

    def interactive(self, command: str | None = None) -> int:
        self.calls.append(("interactive", command or ""))
        return 0

    def lines(self, command: str) -> Iterator[str]:
        self.calls.append(("lines", command))
        yield from self.responder(command).stdout.splitlines(keepends=True)

    def forward(self, flag: str, spec: str) -> int:
        self.calls.append(("forward", flag, spec))
        return 0

    def push(self, local: Path, remote: str) -> None:
        self.calls.append(("push", str(local), remote))

    def pull(self, remote: str, local: Path) -> None:
        self.calls.append(("pull", remote, str(local)))
        if self.on_pull is not None:
            self.on_pull(remote, local)
