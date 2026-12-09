"""QNX target definitions and the TOML file that stores them."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from qtk.errors import QtkError

_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
# Host names, IP addresses (IPv6 too) and SSH aliases; no leading "-", which ssh and scp would
# read as an option (e.g. a shared config with host "-oProxyCommand=...").
_HOST_RE = re.compile(r"^[A-Za-z0-9_.:%\[\]][A-Za-z0-9_.:%\[\]-]*$")
_USER_RE = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_.-]*$")


@dataclass(frozen=True)
class Target:
    """A QNX system reachable over SSH."""

    name: str
    host: str
    user: str = "root"
    port: int = 22
    key: str | None = None
    ssh_options: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not _HOST_RE.match(self.host):
            raise QtkError(f"target {self.name!r}: invalid host {self.host!r}")
        if not _USER_RE.match(self.user):
            raise QtkError(f"target {self.name!r}: invalid user {self.user!r}")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["ssh_options"] = list(self.ssh_options)
        return data


def default_config_path() -> Path:
    override = os.environ.get("QTK_CONFIG")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "qtk" / "targets.toml"


@dataclass
class TargetStore:
    """All configured targets plus the default one, backed by a TOML file."""

    path: Path
    targets: dict[str, Target] = field(default_factory=dict)
    default: str | None = None

    @classmethod
    def load(cls, path: Path | None = None) -> TargetStore:
        path = path or default_config_path()
        store = cls(path=path)
        if not path.exists():
            return store
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise QtkError(f"cannot read {path}: {exc}") from exc
        for name, raw in (data.get("targets") or {}).items():
            store.targets[name] = _target_from_dict(name, raw, path)
        default = data.get("default")
        store.default = default if isinstance(default, str) else None
        return store

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        if self.default:
            lines.append(f"default = {_toml_str(self.default)}")
        for target in sorted(self.targets.values(), key=lambda t: t.name):
            lines += ["", f"[targets.{target.name}]", f"host = {_toml_str(target.host)}"]
            lines += [f"user = {_toml_str(target.user)}", f"port = {target.port}"]
            if target.key:
                lines.append(f"key = {_toml_str(target.key)}")
            if target.ssh_options:
                opts = ", ".join(_toml_str(o) for o in target.ssh_options)
                lines.append(f"ssh_options = [{opts}]")
        self.path.write_text("\n".join(lines).lstrip("\n") + "\n", encoding="utf-8")

    def add(self, target: Target, *, make_default: bool = False) -> None:
        if not _NAME_RE.match(target.name):
            raise QtkError(f"invalid target name {target.name!r}: use letters, digits, - and _")
        self.targets[target.name] = target
        if make_default or self.default is None:
            self.default = target.name

    def remove(self, name: str) -> None:
        if name not in self.targets:
            raise QtkError(f"no target named {name!r}")
        del self.targets[name]
        if self.default == name:
            self.default = next(iter(sorted(self.targets)), None)

    def use(self, name: str) -> None:
        if name not in self.targets:
            raise QtkError(f"no target named {name!r}")
        self.default = name

    def resolve(self, name: str | None = None) -> Target:
        """Pick a target: explicit name, then $QTK_TARGET, then the default."""
        chosen = name or os.environ.get("QTK_TARGET") or self.default
        if not chosen:
            raise QtkError("no target configured; run: qtk target add <name> <host>")
        try:
            return self.targets[chosen]
        except KeyError:
            raise QtkError(f"no target named {chosen!r}") from None


def _target_from_dict(name: str, raw: Any, path: Path) -> Target:
    if not isinstance(raw, dict) or not isinstance(raw.get("host"), str):
        raise QtkError(f"{path}: target {name!r} needs a host")
    port = raw.get("port", 22)
    if not isinstance(port, int) or not 0 < port < 65536:
        raise QtkError(f"{path}: target {name!r} has an invalid port")
    options = raw.get("ssh_options", [])
    if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
        raise QtkError(f"{path}: target {name!r} ssh_options must be a list of strings")
    key = raw.get("key")
    return Target(
        name=name,
        host=raw["host"],
        user=str(raw.get("user", "root")),
        port=port,
        key=key if isinstance(key, str) else None,
        ssh_options=tuple(options),
    )


def _toml_str(value: str) -> str:
    # JSON string escaping is valid TOML basic-string escaping.
    return json.dumps(value, ensure_ascii=False)
