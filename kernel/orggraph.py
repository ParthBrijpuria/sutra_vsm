"""Stage 3, step 1: the org graph. Who the units are, who made whom, what each may spend and
touch, and how they talk. Kept by the kernel; every change bumps the version, rewrites
orggraph.json and logs `orggraph_version` (the UI's org view replays them).

The task graph (Stage 2) and the org graph stay separate: a child owns a slice of the
activity graph; inside it the child runs its own task graph.
"""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Callable


def diff(before: dict, after: dict) -> dict:
    """What a structural change did: units added/removed/changed (field by field), channels added/removed."""
    b = {u["unit_id"]: u for u in before["units"]}
    a = {u["unit_id"]: u for u in after["units"]}
    changed = {uid: {k: [b[uid].get(k), a[uid].get(k)] for k in sorted(set(b[uid]) | set(a[uid]))
                     if k != "budget" and b[uid].get(k) != a[uid].get(k)}
               for uid in sorted(set(a) & set(b))}
    key = lambda c: (c["from"], c["to"], c["kind"])  # noqa: E731
    bc, ac = {key(c) for c in before["channels"]}, {key(c) for c in after["channels"]}
    return {"added": sorted(set(a) - set(b)), "removed": sorted(set(b) - set(a)),
            "changed": {uid: ch for uid, ch in changed.items() if ch},
            "channels_added": [list(c) for c in sorted(ac - bc)], "channels_removed": [list(c) for c in sorted(bc - ac)]}


class OrgGraph:
    def __init__(self, root_id: str, path: Path | None = None, on_change: Callable[[int, dict], None] | None = None,
                 *, saved: dict | None = None):
        self.path, self.on_change = path, on_change
        self.version = 0
        self.units: dict[str, dict] = {}
        self.channels: list[dict] = []  # {from, to, kind}: command/report (parent-child), interface (siblings)
        self._lock = threading.RLock()
        self._batch = 0
        # Stage 5: structural versions only (status/budget updates bump `version` but aren't structural).
        # Each: {version, parent_version, op, reason, approved_by, snapshot}. Rollback restores a snapshot.
        self.history: list[dict] = []
        if saved:
            self.version = saved["version"]
            self.units = {unit["unit_id"]: unit for unit in saved["units"]}
            self.channels = saved["channels"]
            self.history = saved.get("history") or []
            self.update(root_id, status="running")
        else:
            self.add(root_id, parent=None, depth=0, title="root")
        if not self.history:
            self.history.append({"version": self.version, "parent_version": None, "op": "create", "reason": "run start",
                                 "approved_by": "kernel", "snapshot": self._snapshot()})

    # -- Stage 5: structural changes ------------------------------------------------------
    @property
    def structural_version(self) -> int:
        return self.history[-1]["version"]

    def apply(self, op: str, reason: str, approved_by: str, mutate: Callable[["OrgGraph"], None]) -> dict:
        """The one way to change the structure: `mutate` runs under the lock with change events
        held back; the result is one new version whose parent is the last structural version."""
        with self._lock:
            before = self._snapshot()
            self._batch += 1
            try:
                mutate(self)
            except BaseException:
                self.units, self.channels = before["units_by_id"], before["channels"]
                raise
            finally:
                self._batch -= 1
            after = self._snapshot()
            meta = {"op": op, "reason": reason, "approved_by": approved_by, "parent_version": self.structural_version,
                    "diff": diff(self._public(before), self._public(after))}
            self._changed(meta)
            self.history.append({"version": self.version, "parent_version": meta["parent_version"], "op": op,
                                 "reason": reason, "approved_by": approved_by, "snapshot": after})
            if self.path is not None:  # history rides along in orggraph.json for resume
                self._write()
            return meta

    def restore(self, version: int, reason: str, approved_by: str = "kernel", *, snapshot: dict | None = None) -> dict:
        """Roll back: the structure of an earlier structural version becomes a new version."""
        snap = snapshot if snapshot is not None else next(h["snapshot"] for h in self.history if h["version"] == version)

        def put_back(og: "OrgGraph") -> None:
            og.units = copy.deepcopy(snap["units_by_id"])
            og.channels = copy.deepcopy(snap["channels"])
        return self.apply("rollback", f"to v{version}: {reason}", approved_by, put_back)

    def _snapshot(self) -> dict:
        return {"units_by_id": copy.deepcopy(self.units), "channels": copy.deepcopy(self.channels)}

    @staticmethod
    def _public(snap: dict) -> dict:
        return {"units": list(snap["units_by_id"].values()), "channels": snap["channels"]}

    def add(self, unit_id: str, *, parent: str | None, depth: int, title: str, owns: list[str] | None = None,
            budget: dict | None = None, done_checks: list[str] | None = None, activities: list[str] | None = None
            ) -> None:
        with self._lock:
            self.units[unit_id] = {"unit_id": unit_id, "parent": parent, "depth": depth, "title": title,
                                   # copies: a structural move edits these lists, never a caller's
                                   "owns": list(owns or []), "done_checks": list(done_checks or []),
                                   "activities": list(activities or []), "status": "running", "mode": None,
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
                    u[k] = list(v) if isinstance(v, list) else v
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

    def _changed(self, meta: dict | None = None) -> None:
        if self._batch:
            return
        self.version += 1
        data = self.to_json()
        self._write()
        if self.on_change:
            if meta is None:
                self.on_change(self.version, data)
            else:
                self.on_change(self.version, data, meta)

    def _write(self) -> None:
        if self.path is not None:
            data = {**self.to_json(), "history": [{k: v for k, v in h.items()} for h in getattr(self, "history", [])]}
            self.written = json.dumps(data, indent=2).encode("utf-8")
            self.path.write_bytes(self.written)

    def matches_file(self, f: Path) -> bool:
        """Is orggraph.json what the kernel last wrote? (the parent's escape watch)"""
        with self._lock:
            return (f.read_bytes() if f.is_file() else None) == getattr(self, "written", None)
