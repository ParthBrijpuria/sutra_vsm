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

import json
import re
import threading
from pathlib import Path
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from kernel.charter import Charter
    from kernel.unit_runner import Ctx

FUNCTIONS = ("budget_allocation", "interface_changes", "quality_bar", "creating_children", "accepting_s4",
             "alarm_handling", "goal_change")
RIGHTS = ("decide", "propose", "never")
HUMAN = "human"
KEYWORDS = {
    "budget_allocation": {"budget", "money", "spend", "spending"},
    "quality_bar": {"test", "tests", "testing", "quality", "acceptance", "done check", "done checks"},
    "creating_children": {"child", "children", "split", "delegate", "delegation", "unfold"},
    "interface_changes": {"interface", "interfaces", "contract", "contracts"},
    "goal_change": {"goal", "scope"},
    "accepting_s4": {"s4"},
    "alarm_handling": {"alarm", "alarms"},
}


def _functions(entry: str) -> list[str]:
    from kernel.charter import NEVER
    # These are hard limits on specific behavior, not a ban on the entire function.
    if entry in NEVER:
        return ["goal_change"] if entry.startswith("change the goal") else []
    name = "_".join(entry.lower().split())
    if name in FUNCTIONS:
        return [name]
    # A ban on editing a particular path does not prohibit changing an interface by proposal.
    text = re.sub(r"(?:[\w.-]+/)+[\w.-]+", "", entry.lower())
    phrase = " ".join(re.findall(r"[a-z0-9]+", text))
    return [function for function, keywords in KEYWORDS.items()
            if any(f" {keyword} " in f" {phrase} " for keyword in keywords)]


class FunctionsTable:
    def __init__(self, log=None, *, path: Path | None = None, max_depth: int | None = None):
        self.log = log
        self.path = path
        self.max_depth = max_depth
        self.version = 0
        self.rows: dict[str, dict] = {}  # unit id -> {"parent", "depth", "rights": {function: right}}
        self._lock = threading.RLock()
        self._written: bytes | None = None
        if path is not None and path.is_file() and log is not None:
            from log.events import read_events
            last = next((e.data for e in reversed(read_events(log.path)) if e.type == "functions_table"), None)
            if last is not None:
                self.version = last["version"]
                self.rows = {r["unit_id"]: {"parent": r["parent"], "depth": r["depth"],
                                             "rights": {f: r[f] for f in FUNCTIONS},
                                             "unmapped": r.get("unmapped", [])} for r in last["rows"]}
                self._written = self._encode(last)

    def default_rights(self, parent_id: str | None, depth: int, may_unfold: bool,
                       charter: Charter | None = None) -> dict[str, str]:
        """Map function IDs and charter wording onto the kernel's default rights."""
        root = parent_id is None
        rights = {"budget_allocation": "decide", "interface_changes": "decide" if root else "propose",
                  "quality_bar": "decide" if root else "propose", "creating_children": "decide",
                  "accepting_s4": "decide", "alarm_handling": "decide", "goal_change": "propose" if root else "never"}
        if charter is not None:
            decision = charter.decision_rights
            for right, entries in zip(RIGHTS, (decision.may_decide, decision.must_ask, decision.never)):
                for entry in entries:
                    for function in _functions(entry):
                        rights[function] = right
        if not may_unfold or (self.max_depth is not None and depth >= self.max_depth):
            rights["creating_children"] = "never"
        if rights["goal_change"] == "decide":
            rights["goal_change"] = "propose"
        return rights

    def add_unit(self, unit_id: str, parent_id: str | None, charter=None, depth: int = 0,
                 may_unfold: bool = True) -> None:
        from kernel.charter import NEVER
        with self._lock:
            rights = self.default_rights(parent_id, depth, may_unfold, charter)
            unmapped = []
            if charter is not None:
                decision = charter.decision_rights
                for right, entries in zip(RIGHTS, (decision.may_decide, decision.must_ask, decision.never)):
                    unmapped.extend({"right": right, "text": entry} for entry in entries
                                    if entry not in NEVER and not _functions(entry))
            row = {"parent": parent_id, "depth": depth, "rights": rights, "unmapped": unmapped}
            if row == self.rows.get(unit_id):
                return
            self.replace_rows({**self.rows, unit_id: row})

    def replace_rows(self, rows: dict) -> None:
        """Publish a functions-table change through the existing file and event path."""
        with self._lock:
            if rows == self.rows:
                return
            version = self.version + 1
            data = {"version": version, "rows": self._flatten(rows)}
            if self.path is not None:
                written = self._encode(data)
                # Keep the temporary file outside the watched run directory.
                temp = self.path.parent.parent / f".{self.path.parent.name}-functions.tmp"
                temp.write_bytes(written)
                temp.replace(self.path)
                self._written = written
            self.rows, self.version = rows, version
            if self.log is not None:
                self.log.ours("functions_table", f"functions table v{self.version} · {len(self.rows)} unit(s)",
                              **data)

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
            return self._flatten(self.rows)

    @staticmethod
    def _flatten(rows: dict) -> list[dict]:
        return [{"unit_id": u, "parent": r["parent"], "depth": r["depth"], **r["rights"],
                 **({"unmapped": r["unmapped"]} if r["unmapped"] else {})}
                for u, r in rows.items()]

    @staticmethod
    def _encode(data: dict) -> bytes:
        return (json.dumps(data, indent=2) + "\n").encode("utf-8")

    def matches_file(self, path: Path) -> bool:
        with self._lock:
            return (path.read_bytes() if path.is_file() else None) == self._written


def table_of(ctx: "Ctx") -> FunctionsTable:
    """The run's table, kept on the run tree and seeded from an existing root charter."""
    from kernel.charter import Charter
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    with tree._lock:
        table = tree.extra.get("functions")
        if table is None:
            root = tree.live[tree.root_id]
            table = tree.extra["functions"] = FunctionsTable(tree.log, path=root.run_dir / "functions.json",
                                                             max_depth=tree.max_depth)
            path = root.run_dir / "charter.json"
            if tree.root_id not in table.rows and path.is_file():
                charter = Charter.model_validate_json(path.read_text(encoding="utf-8"))
                table.add_unit(tree.root_id, None, charter, root.depth, root.may_unfold)
        return table


def allocation_allowed(ctx: "Ctx", function: str, subject: str) -> bool:
    """Use the delegated unit's ledger or charter limits under the recorded owner's authority."""
    table = table_of(ctx)
    right = table.right(ctx.unit_id, function)
    owner = table.owner_for(ctx.unit_id, function)
    allowed = owner != HUMAN and right != "never"
    if owner != ctx.unit_id:
        ctx.log.ours("function_routed", f"{function}: {owner}"[:120], function=function, to_unit=owner,
                     unit_id=subject, allowed=allowed)
    return allowed


def requires_quality_recheck(ctx: "Ctx", unit_id: str) -> bool:
    """A child whose quality bar was narrowed to `never` must pass an independent done-check re-run
    (S3* on every done report, and a re-run inside its own audits). The root has no parent to check it."""
    table = table_of(ctx)
    row = table.rows.get(unit_id)
    return row is not None and row["parent"] is not None and table.right(unit_id, "quality_bar") == "never"


def guarded_interface_proposal(ctx: "Ctx", propose: Callable) -> Callable:
    """Guard a child's shared interface request before the parent can change its registry."""
    def submit(unit_id: str, task_id: str | None, proposal: dict) -> tuple:
        table = table_of(ctx)
        for actor, action in ((ctx.unit_id, "request"), (ctx.parent_unit_id, "approve")):
            if actor is not None and table.right(actor, "interface_changes") == "never":
                why = f"{actor} may not {action} shared interface changes"
                ctx.log.ours("guard_blocked", why, kind="scope", unit_id=actor, reason=why)
                return False, why, None
        return propose(unit_id, task_id, proposal)

    return submit
