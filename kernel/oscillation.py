"""Run-wide limits for applying structural changes."""

from __future__ import annotations

import time
from datetime import datetime
from typing import TYPE_CHECKING

from kernel import config, loadmeter
from kernel.tree import tree_of
from log.events import read_events

if TYPE_CHECKING:
    from kernel.restructure import Plan
    from kernel.unit_runner import Ctx

DEFAULTS = {"cooldown_s": 120, "max_changes": 3, "max_usd": 0.50}
REVERSE = {"split": "merge", "merge": "split"}


def limits() -> dict:
    return {**DEFAULTS, **(config.load_engines().get("restructure") or {})}


def _remember(state: dict, op: str, units: set[str], applied_at: float) -> None:
    state["count"] += 1
    for uid in units:
        previous = state["last_by_unit"].get(uid)
        if previous is None or applied_at >= previous[1]:
            state["last_by_unit"][uid] = (op, applied_at)


def _state(tree, events) -> dict:
    state = tree.extra.get("restructure")
    if state is None:
        state = tree.extra["restructure"] = {"count": 0, "last_by_unit": {}}
        # Human pauses rebuild the RunTree while preserving the run's event log.
        for event in events:
            if event.type not in {"restructure_applied", "restructure_rolled_back"}:
                continue
            data = event.data
            plan = data.get("plan") or data
            units = set(plan.get("affected") or [])
            units.update(unit["unit_id"] for unit in plan.get("add") or [])
            units.update(plan.get("remove") or [])
            if uid := plan.get("unit") or data.get("unit_id") or event.unit_id:
                units.add(uid)
            op = plan.get("op") or data.get("op")
            applied_at = data.get("applied_at")
            if event.type == "restructure_rolled_back":
                op = REVERSE.get(op, op)
                applied_at = data.get("rolled_back_at")
            if applied_at is None:
                applied_at = datetime.fromisoformat(event.time).timestamp()
            _remember(state, op, units, applied_at)
    return state


def record(ctx: Ctx, plan: Plan, applied_at: float, *, rollback: bool = False) -> None:
    """Count the change and start its cooldown using Unix seconds."""
    tree = tree_of(ctx)
    units = {plan.unit, *plan.affected, *plan.remove, *(unit["unit_id"] for unit in plan.add)}
    with tree._lock:
        state = tree.extra.get("restructure")
        if state is None:
            state = _state(tree, read_events(tree.log.path))
        op = REVERSE.get(plan.op, plan.op) if rollback else plan.op
        _remember(state, op, units, applied_at)


def check(ctx: Ctx, plan: Plan) -> tuple[bool, str, str]:
    tree = tree_of(ctx)
    cfg = limits()
    with tree._lock:
        events = read_events(tree.log.path)
        state = _state(tree, events)
        if state["count"] >= cfg["max_changes"]:
            return False, "restructure_budget", f"Run has used {state['count']} structural changes."
        spent = loadmeter.restructuring(events)["cost_usd"]
        if spent >= cfg["max_usd"]:
            return False, "restructure_budget", f"Run has spent ${spent:.4f} on restructuring management."

        now = time.time()
        for uid in sorted({plan.unit, *plan.affected}):
            previous = state["last_by_unit"].get(uid)
            if previous is None:
                continue
            op, applied_at = previous
            left = cfg["cooldown_s"] - (now - applied_at)
            if left > 0:
                if REVERSE.get(op) == plan.op:
                    return False, "split_merge_cooldown", f"{uid} cannot {plan.op} for {left:.1f}s after {op}."
                return False, "restructure_cooldown", f"{uid} is cooling down for {left:.1f}s after {op}."
    return True, "anti_oscillation", "Restructuring budget and cooldown allow this change."


def register(checks_list: list) -> None:
    checks_list.append(check)
