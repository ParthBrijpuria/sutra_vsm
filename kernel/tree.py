"""Stage 4, step 1: the run tree. One per run, shared by every unit's Ctx, so the kernel can
enforce what no single unit can see:

  max_depth        a unit deeper than this is never made (the root is depth 0)
  max_units        units made in the whole run (each unit id once; a retry is the same unit)
  max_live_units   units running at the same time
  cancel           the root flag; nested stops only cancel descendants of the stopping attempt
  goal             the user's original words (S5 checks every charter against them, not only the parent's)

Knobs live in engines.yaml `recursion:`. Budget conservation needs no tree: every child's carve
is a reservation in its own parent's ledger, so a grandchild can never draw on the run pool.
"""

from __future__ import annotations

import threading
import weakref
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

DEFAULTS = {"max_depth": 3, "max_units": 12, "max_live_units": 8}

# Live trees by run id, so the process that started a run (the workbench) can reach it to cancel it.
# Weak values: a tree nobody holds any more drops out even if close() was never called.
_LIVE: weakref.WeakValueDictionary = weakref.WeakValueDictionary()
_LIVE_LOCK = threading.Lock()


def live_tree(run_id: str) -> "RunTree | None":
    """The tree of a run still going in this process, or None."""
    with _LIVE_LOCK:
        return _LIVE.get(run_id)


def recursion_config() -> dict:
    from kernel import config
    return {**DEFAULTS, **(config.load_engines().get("recursion") or {})}


class CancelScope(threading.Event):
    """One unit attempt's cancellation, inherited by its children."""

    def __init__(self, parent: CancelScope | None = None):
        super().__init__()
        self.parent = parent
        self.children_stopped = threading.Event()

    def is_set(self) -> bool:
        return super().is_set() or (self.parent is not None and
                                    (self.parent.children_stopped.is_set() or self.parent.is_set()))


class RunTree:
    def __init__(self, root: "Ctx", cfg: dict | None = None):
        self.cfg = {**DEFAULTS, **(cfg if cfg is not None else recursion_config())}
        self.root_id = root.unit_id
        self.goal = (root.options or {}).get("goal") or ""
        self.log = root.log
        self.cancel = root.cancel
        self.units: dict[str, dict] = {root.unit_id: {"depth": 0, "parent": None, "path": [root.unit_id]}}
        self.live: dict[str, "Ctx"] = {root.unit_id: root}
        self.og = None  # the run-wide org graph (made by the first unit that unfolds)
        self.extra: dict = {}  # later steps keep run-wide state here (alarms, S4 counts, the functions table)
        self.cancelled_by: str | None = None
        self._lock = threading.RLock()
        self.run_id = getattr(root, "run_id", None)
        if isinstance(self.run_id, str):
            with _LIVE_LOCK:
                _LIVE[self.run_id] = self

    def close(self) -> None:
        """The run ended: it can no longer be reached by run id."""
        with _LIVE_LOCK:
            if isinstance(self.run_id, str) and _LIVE.get(self.run_id) is self:
                del _LIVE[self.run_id]

    @property
    def max_depth(self) -> int:
        return int(self.cfg["max_depth"])

    def units_left(self) -> int:
        with self._lock:
            return max(0, int(self.cfg["max_units"]) - len(self.units))

    def path(self, unit_id: str) -> list[str]:
        return list(self.units.get(unit_id, {}).get("path") or [unit_id])

    def admit(self, parent_id: str, unit_id: str, depth: int) -> tuple[str, str] | None:
        """May this unit be made? None, or (guard kind, reason). Counts it when admitted."""
        with self._lock:
            if depth > self.max_depth:
                return "depth", f"{unit_id} would be at depth {depth} (max {self.max_depth})"
            if unit_id not in self.units and len(self.units) >= int(self.cfg["max_units"]):
                return "units", f"{len(self.units)} units already made in this run (max {self.cfg['max_units']})"
            if len(self.live) >= int(self.cfg["max_live_units"]):
                return "units", f"{len(self.live)} units running now (max {self.cfg['max_live_units']})"
            self.units[unit_id] = {"depth": depth, "parent": parent_id, "path": [*self.path(parent_id), unit_id]}
            return None

    def started(self, ctx: "Ctx") -> None:
        with self._lock:
            if ctx.cancel.is_set():
                ctx.cancel.set()
            self.live[ctx.unit_id] = ctx

    def finished(self, unit_id: str) -> None:
        with self._lock:
            self.live.pop(unit_id, None)

    def cancel_all(self, by: str, reason: str) -> None:
        """Stop the entire run and kill its in-flight processes. Logged once."""
        with self._lock:
            if self.cancelled_by is not None:
                return
            self.cancelled_by = by
            stopped = dict(self.live)
            for ctx in stopped.values():
                ctx.cancel.set()
        self._kill(stopped, self.root_id, by, reason)

    def cancel_descendants(self, ctx: Ctx, reason: str) -> None:
        """Stop this attempt's descendants, including children still being admitted."""
        with self._lock:
            if ctx.cancel.children_stopped.is_set() or ctx.cancel.is_set():
                return
            ctx.cancel.children_stopped.set()
            stopped = {uid: child for uid, child in self.live.items() if ctx.unit_id in self.path(uid)[:-1]}
            for child in stopped.values():
                child.cancel.set()
        self._kill(stopped, ctx.unit_id, ctx.unit_id, reason)

    def _kill(self, stopped: dict[str, Ctx], scope: str, by: str, reason: str) -> None:
        killed = 0
        for c in stopped.values():
            try:
                killed += c.sandbox.executor().kill_all() or 0
            except Exception:  # noqa: BLE001  best effort: the flag still stops them at the next call
                pass
        self.log.ours("cancel_propagated", f"{by} stopped {len(stopped)} unit(s): {reason}"[:120], by=by,
                      scope=scope, reason=reason, units=sorted(stopped), killed=killed)


def tree_of(ctx: "Ctx") -> RunTree:
    """The run's tree; a root made without one (tests, old callers) gets it on first use."""
    if getattr(ctx, "tree", None) is None:
        ctx.tree = RunTree(ctx)
    return ctx.tree
