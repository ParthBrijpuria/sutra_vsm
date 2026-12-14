"""Stage 3, step 1: the org graph. Who the units are, who made whom, what each may spend and
touch, and how they talk. Kept by the kernel; every change bumps the version, rewrites
orggraph.json and logs `orggraph_version` (the UI's org view replays them).

The task graph (Stage 2) and the org graph stay separate: a child owns a slice of the
activity graph; inside it the child runs its own task graph.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable


class OrgGraph:
    def __init__(self, root_id: str, path: Path | None = None, on_change: Callable[[int, dict], None] | None = None,
                 *, saved: dict | None = None):
        self.path, self.on_change = path, on_change
        self.version = 0
        self.units: dict[str, dict] = {}
        self.channels: list[dict] = []  # {from, to, kind}: command/report (parent-child), interface (siblings)
        self._lock = threading.RLock()
        if saved:
            self.version = saved["version"]
            self.units = {unit["unit_id"]: unit for unit in saved["units"]}
            self.channels = saved["channels"]
            self.update(root_id, status="running")
        else:
            self.add(root_id, parent=None, depth=0, title="root")

    def add(self, unit_id: str, *, parent: str | None, depth: int, title: str, owns: list[str] | None = None,
            budget: dict | None = None, done_checks: list[str] | None = None, activities: list[str] | None = None
            ) -> None:
        with self._lock:
            self.units[unit_id] = {"unit_id": unit_id, "parent": parent, "depth": depth, "title": title,
                                   "owns": owns or [], "done_checks": done_checks or [],
                                   "activities": activities or [], "status": "running", "mode": None,
                                   "trust": "normal", "attempts": 0,
                                   "budget": {"carved_usd": None, "spent_usd": 0.0, "returned_usd": None,
                                              **(budget or {})}}
            if parent:
                self.channels.append({"from": parent, "to": unit_id, "kind": "command"})
                self.channels.append({"from": unit_id, "to": parent, "kind": "report"})
            self._changed()

    def update(self, unit_id: str, **fields) -> None:
        with self._lock:
            u = self.units[unit_id]
            for k, v in fields.items():
                if k == "budget":
                    u["budget"].update(v)
                else:
                    u[k] = v
            self._changed()

    def link(self, a: str, b: str, kind: str) -> None:
        with self._lock:
            ch = {"from": a, "to": b, "kind": kind}
            if ch not in self.channels:
                self.channels.append(ch)
                self._changed()

    def children(self, unit_id: str) -> list[str]:
        return [u for u, d in self.units.items() if d["parent"] == unit_id]

    def to_json(self) -> dict:
        with self._lock:
            return {"version": self.version, "units": [dict(u, budget=dict(u["budget"])) for u in self.units.values()],
                    "channels": [dict(c) for c in self.channels]}

    def _changed(self) -> None:
        self.version += 1
        data = self.to_json()
        if self.path is not None:
            self.written = json.dumps(data, indent=2).encode("utf-8")
            self.path.write_bytes(self.written)
        if self.on_change:
            self.on_change(self.version, data)

    def matches_file(self, f: Path) -> bool:
        """Is orggraph.json what the kernel last wrote? (the parent's escape watch)"""
        with self._lock:
            return (f.read_bytes() if f.is_file() else None) == getattr(self, "written", None)
