"""Route structured alarms immediately through the run's functions table."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING
from uuid import uuid4

from kernel.functions import HUMAN, table_of
from kernel.tree import tree_of
from log.events import read_events

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

TYPES = ("blocked", "unsafe_action", "goal_looks_wrong", "budget_exhausted")
MAX_PER_UNIT = 3
SCHEMA = {
    "type": "object",
    "properties": {"type": {"type": "string", "enum": list(TYPES)}, "why": {"type": "string"}},
    "required": ["type", "why"],
}


def _state(tree):
    state = tree.extra.get("alarms")
    if state is None:
        state = tree.extra["alarms"] = {
            "units": Counter(), "types": Counter(), "suppressed": 0, "questions": [],
        }
        # A human answer resumes the same run with a new tree and the same log.
        for event in read_events(tree.log.path):
            if event.type == "alarm_raised":
                state["units"][event.data["unit_id"]] += 1
                state["types"][event.data["type"]] += 1
                state["suppressed"] += int(event.data["suppressed"])
    return state


def signal(ctx: Ctx, kind: str, why: str, *, source: str = "code",
           unit_id: str | None = None, action: str = "acknowledged") -> None:
    if kind not in TYPES:
        raise ValueError(f"unknown alarm type {kind!r}")
    tree = tree_of(ctx)
    uid, alarm_id, why = unit_id or ctx.unit_id, str(uuid4()), why[:500]
    log = ctx.log if uid == ctx.unit_id else tree.log.for_unit(uid, ctx.unit_id)
    with tree._lock:
        state = _state(tree)
        state["units"][uid] += 1
        state["types"][kind] += 1
        suppressed = state["units"][uid] > MAX_PER_UNIT
        state["suppressed"] += int(suppressed)
    log.ours("alarm_raised", f"{kind}: {why}"[:120], alarm_id=alarm_id, type=kind,
             unit_id=uid, source=source, text=why, suppressed=suppressed)
    if suppressed:
        return

    rule = "goal_change" if kind == "goal_looks_wrong" else "alarm_handling"
    # A unit's alarm_handling right is authority over alarms from the units below it: the unit
    # that hit the problem (a breached slice, a refused carve) can't act on it, so routing starts
    # at its parent; the root handles its own. A child refused before admission has no row yet.
    table = table_of(ctx)
    subject = uid if uid in tree.units and uid in table.rows else ctx.unit_id
    start = table.rows[subject]["parent"] if subject in table.rows else None
    owner = table.owner_for(start or subject, rule)
    path = tree.path(owner)
    level = HUMAN if owner == HUMAN else len(path) - 1
    log.ours("alarm_routed", f"{kind} routed to {owner}", alarm_id=alarm_id, to_unit=owner, level=level, rule=rule)
    if owner == HUMAN:
        ask_human(ctx, why, source="alarm", alarm_id=alarm_id)
    else:
        log.ours("alarm_resolved", f"{owner}: {action}", alarm_id=alarm_id, by=owner, action=action)


def from_worker(ctx: Ctx, result: object) -> None:
    alarm = result.get("alarm") if isinstance(result, dict) else None
    if isinstance(alarm, dict) and alarm.get("type") in TYPES and isinstance(alarm.get("why"), str):
        why = alarm["why"].strip()
        if why:
            signal(ctx, alarm["type"], why, source="worker")


def ask_human(ctx: Ctx, question: str, *, source: str, alarm_id: str | None = None) -> None:
    tree = tree_of(ctx)
    data = {"question": question, "source": source, "unit_id": ctx.unit_id}
    if alarm_id is not None:
        data["alarm_id"] = alarm_id
    with tree._lock:
        _state(tree)["questions"].append(data)
    tree.cancel_all(ctx.unit_id, f"{source} needs a human")


def pending(ctx: Ctx) -> list[dict]:
    tree = ctx.tree
    if tree is None:
        return []
    with tree._lock:
        return list((tree.extra.get("alarms") or {}).get("questions", []))


def check_pause(ctx: Ctx) -> None:
    questions = pending(ctx)
    if questions:
        from kernel.unit_runner import NeedsHuman
        raise NeedsHuman(questions)


def answered(ctx: Ctx, questions: list[dict]) -> None:
    for question in questions:
        if alarm_id := question.get("alarm_id"):
            ctx.log.ours("alarm_resolved", "human answered the alarm", alarm_id=alarm_id,
                         by=HUMAN, action="answered")


def summary(ctx: Ctx) -> dict:
    tree = tree_of(ctx)
    with tree._lock:
        state = _state(tree)
        counts = {kind: state["types"][kind] for kind in TYPES}
        return {"total": sum(counts.values()), "by_type": counts, "suppressed": state["suppressed"]}
