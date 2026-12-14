"""Stage 4, step 7: the recursion/functions table. For each unit and function, the unit's right:
decide alone, propose upward, or never touch. Code, per run, versioned (`functions.json`, event
`functions_table`). The kernel and alarm routing read it.

READ API (fixed now; steps 4-6 build on it, step 7 fills in how rows are made):
    table_of(ctx) -> FunctionsTable          the run's table (kept on the run tree)
    FunctionsTable.right(unit_id, function)  "decide" | "propose" | "never"
    FunctionsTable.owner_for(unit_id, function) -> unit id or "human"
                                             the lowest unit at or above unit_id that may decide it
    FunctionsTable.add_unit(unit_id, parent_id, charter, depth, may_unfold)
                                             a new row (bumps the version, logs functions_table)
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

FUNCTIONS = ("budget_allocation", "interface_changes", "quality_bar", "creating_children", "accepting_s4",
             "alarm_handling", "goal_change")
RIGHTS = ("decide", "propose", "never")
HUMAN = "human"


class FunctionsTable:
    def __init__(self, log=None):
        self.log = log
        self.version = 0
        self.rows: dict[str, dict] = {}  # unit id -> {"parent", "depth", "rights": {function: right}}
        self._lock = threading.RLock()

    def default_rights(self, parent_id: str | None, depth: int, may_unfold: bool, charter=None) -> dict[str, str]:
        """Step 7 replaces this with rights built from the charter's decision rights."""
        root = parent_id is None
        return {"budget_allocation": "decide", "interface_changes": "decide" if root else "propose",
                "quality_bar": "decide" if root else "never",
                "creating_children": "decide" if may_unfold else "never",
                "accepting_s4": "decide", "alarm_handling": "decide", "goal_change": "propose" if root else "never"}

    def add_unit(self, unit_id: str, parent_id: str | None, charter=None, depth: int = 0,
                 may_unfold: bool = True) -> None:
        with self._lock:
            self.rows[unit_id] = {"parent": parent_id, "depth": depth,
                                  "rights": self.default_rights(parent_id, depth, may_unfold, charter)}
            self.version += 1
            if self.log is not None:
                self.log.ours("functions_table", f"functions table v{self.version} · {len(self.rows)} unit(s)",
                              version=self.version, rows=self.as_rows())

    def right(self, unit_id: str, function: str) -> str:
        with self._lock:
            row = self.rows.get(unit_id)
            return (row or {}).get("rights", {}).get(function, "never")

    def owner_for(self, unit_id: str, function: str) -> str:
        with self._lock:
            u: str | None = unit_id
            while u is not None and u in self.rows:
                if self.right(u, function) == "decide":
                    return u
                u = self.rows[u]["parent"]
            return HUMAN

    def as_rows(self) -> list[dict]:
        with self._lock:
            return [{"unit_id": u, "parent": r["parent"], "depth": r["depth"], **r["rights"]}
                    for u, r in self.rows.items()]


def table_of(ctx: "Ctx") -> FunctionsTable:
    """The run's table, kept on the run tree; the root's row is added on first use."""
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    t = tree.extra.get("functions")
    if t is None:
        t = tree.extra["functions"] = FunctionsTable(tree.log)
        t.add_unit(tree.root_id, None, None, 0, True)
    return t
