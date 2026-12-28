"""Reduce a JSON response to its shape: {path: [types]}, without any values."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

# Dict keys that are data rather than field names.
_DYNAMIC_KEYS = (
    (re.compile(r"^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.I), "{mac}"),
    (re.compile(r"^\d{1,3}(\.\d{1,3}){3}$"), "{ip}"),
    (re.compile(r"^\d+$"), "{number}"),
    (re.compile(r"^[0-9a-f-]{24,36}$", re.I), "{id}"),
)
_TYPES = {bool: "bool", int: "number", float: "number", str: "string", type(None): "null"}


def _key(key: str) -> str:
    return next((label for rx, label in _DYNAMIC_KEYS if rx.match(key)), key)


def shape(value: Any) -> dict[str, list[str]]:
    found: dict[str, set[str]] = {}

    def walk(v: Any, path: str) -> None:
        if isinstance(v, dict):
            found.setdefault(path or ".", set()).add("object")
            for k, child in v.items():
                walk(child, f"{path}.{_key(k)}" if path else _key(k))
        elif isinstance(v, list):
            found.setdefault(path or ".", set()).add("array")
            for child in v:
                walk(child, f"{path}[]")
        else:
            found.setdefault(path or ".", set()).add(_TYPES[type(v)])

    walk(value, "")
    return {p: sorted(t) for p, t in sorted(found.items())}


@dataclass(slots=True)
class Drift:
    broken: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)  # no data to judge a needed field
    notes: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "BROKEN" if self.broken else "INCONCLUSIVE" if self.unknown else "OK"


def compare(
    known: dict[str, list[str]], now: dict[str, list[str]], needs: tuple[str, ...]
) -> Drift:
    """Compare a live shape with the saved one. An empty list proves nothing."""
    drift = Drift()

    def under_empty_list(path: str) -> bool:
        parents = [path[: m.start()] or "." for m in re.finditer(r"\[\]", path)]
        return any(
            "array" in now.get(p, []) and not any(q.startswith(f"{'' if p == '.' else p}[]") for q in now)
            for p in parents
        )

    for path in sorted(set(known) | set(needs)):
        needed = path in needs
        if path not in now:
            if needed:
                (drift.unknown if under_empty_list(path) else drift.broken).append(
                    f"{path}: missing"
                )
            else:
                drift.notes.append(f"{path}: not seen")
        elif path in known:
            new = set(now[path]) - set(known[path]) - {"null"}
            if new:
                (drift.broken if needed else drift.notes).append(
                    f"{path}: was {'/'.join(known[path])}, now {'/'.join(now[path])}"
                )
    drift.notes += [f"{p}: new" for p in now if p not in known]
    return drift
