"""Route structured alarms immediately through the run's functions table."""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from uuid import uuid4

from kernel.functions import HUMAN, table_of
from kernel.tree import tree_of
from log.events import read_events

if TYPE_CHECKING:
    from kernel.restructure import Plan
    from kernel.unit_runner import Ctx

TYPES = ("blocked", "unsafe_action", "goal_looks_wrong", "budget_exhausted")
MAX_PER_UNIT = 3
UNSUPPRESSED = {"unsafe_action", "goal_looks_wrong"}
SCHEMA = {
    "type": "object",
    "properties": {"type": {"type": "string", "enum": list(TYPES)}, "why": {"type": "string"}},
    "required": ["type", "why"],
}


@dataclass(frozen=True)
class Alarm:
    id: str
    unit_id: str
    kind: str
    text: str
    action: str
    refusal: bool = False


def _state(tree):
    state = tree.extra.get("alarms")
    if state is None:
        state = tree.extra["alarms"] = {
            "units": Counter(), "types": Counter(), "suppressed": 0, "questions": [],
            "queues": defaultdict(deque),
        }
        # A human answer resumes the same run with a new tree and the same log.
        for event in read_events(tree.log.path):
            if event.type == "alarm_raised":
                state["units"][event.data["unit_id"], event.data["type"]] += 1
                state["types"][event.data["type"]] += 1
                state["suppressed"] += int(event.data["suppressed"])
    return state


def signal(ctx: Ctx, kind: str, why: str, *, source: str = "code",
           unit_id: str | None = None, action: str = "", refusal: bool = False) -> None:
    if kind not in TYPES:
        raise ValueError(f"unknown alarm type {kind!r}")
    tree = tree_of(ctx)
    uid, alarm_id, why = unit_id or ctx.unit_id, str(uuid4()), why[:500]
    log = ctx.log if uid == ctx.unit_id else tree.log.for_unit(uid, ctx.unit_id)
    with tree._lock:
        state = _state(tree)
        state["units"][uid, kind] += 1
        state["types"][kind] += 1
        suppressed = kind not in UNSUPPRESSED and state["units"][uid, kind] > MAX_PER_UNIT
        state["suppressed"] += int(suppressed)
    log.ours("alarm_raised", f"{kind}: {why}"[:120], alarm_id=alarm_id, type=kind,
             unit_id=uid, source=source, text=why, suppressed=suppressed)
    if suppressed:
        return

    alarm = Alarm(alarm_id, uid, kind, why, action, refusal)
    table = table_of(ctx)
    parent = (table.rows.get(uid) or tree.units.get(uid) or {}).get("parent")
    # An admission refusal is already the refuser's decision. A breach starts at its parent.
    start = ctx.unit_id if refusal else parent or ctx.unit_id
    if kind == "goal_looks_wrong" and uid == tree.root_id:
        _route(ctx, alarm, HUMAN, "goal_change", log=log)
    else:
        owner = start if refusal or kind == "goal_looks_wrong" else _owner(ctx, start)
        _route(ctx, alarm, owner, "alarm_handling", log=log)


def _owner(ctx: Ctx, start: str) -> str:
    tree = tree_of(ctx)
    owner = table_of(ctx).owner_for(start, "alarm_handling")
    return tree.root_id if owner == HUMAN else owner


def _route(ctx: Ctx, alarm: Alarm, owner: str, rule: str, *, log=None) -> None:
    tree = tree_of(ctx)
    log = log or ctx.log
    level = HUMAN if owner == HUMAN else len(tree.path(owner)) - 1
    if owner != HUMAN:
        level = table_of(ctx).rows.get(owner, {}).get("depth", level)
    with tree._lock:
        log.ours("alarm_routed", f"{alarm.kind} routed to {owner}", alarm_id=alarm.id,
                 to_unit=owner, level=level, rule=rule)
        if owner != HUMAN:
            _state(tree)["queues"][owner].append(alarm)
    if owner == HUMAN:
        ask_human(ctx, alarm.text, source="alarm", alarm_id=alarm.id)


def escalate_budget(ctx: Ctx, alarm: Alarm) -> bool:
    if ctx.parent_unit_id is None:
        return False
    _route(ctx, replace(alarm, unit_id=ctx.unit_id, refusal=False),
           _owner(ctx, ctx.parent_unit_id), "alarm_handling")
    return True


def resolve(ctx: Ctx, alarm: Alarm, action: str) -> None:
    ctx.log.ours("alarm_resolved", f"{ctx.unit_id}: {action}", alarm_id=alarm.id,
                 by=ctx.unit_id, action=action)


def poll(ctx: Ctx, handle=None) -> None:
    tree = tree_of(ctx)
    with tree._lock:
        queue = _state(tree)["queues"].pop(ctx.unit_id, ())
    for alarm in queue:
        if alarm.kind == "goal_looks_wrong":
            # A parent can reassign work within the existing goal. A goal alarm asks to
            # reconsider that goal itself, so the parent escalates it for a human decision.
            _route(ctx, alarm, HUMAN, "goal_change")
            continue
        if handle is not None and handle(alarm):
            continue
        if alarm.kind == "budget_exhausted" and escalate_budget(ctx, alarm):
            continue
        if alarm.kind == "blocked" and not alarm.action:
            with ctx._lock:
                ctx.notes.append(f"Blocked work: {alarm.text}. Address it on the next attempt.")
            resolve(ctx, alarm, "recovery instructions recorded")
        else:
            action = alarm.action or {"unsafe_action": "changes refused",
                                      "budget_exhausted": "additional spending refused"}[alarm.kind]
            resolve(ctx, alarm, action)


def from_worker(ctx: Ctx, result: object) -> None:
    alarm = result.get("alarm") if isinstance(result, dict) else None
    if isinstance(alarm, dict) and alarm.get("type") in TYPES and isinstance(alarm.get("why"), str):
        why = alarm["why"].strip()
        if why:
            signal(ctx, alarm["type"], why, source="worker")
            if alarm["type"] == "unsafe_action":
                from kernel.unit import UnitStatus
                from kernel.unit_runner import UnitStop
                raise UnitStop(UnitStatus.guard_blocked, why)


def ask_human(ctx: Ctx, question: str, *, source: str, alarm_id: str | None = None, plan: Plan | None = None) -> None:
    tree = tree_of(ctx)
    data = {"question": question, "source": source, "unit_id": ctx.unit_id}
    if alarm_id is not None:
        data["alarm_id"] = alarm_id
    if plan is not None:
        data.update(plan_id=plan.id, plan=plan.as_dict())
        if tree.og is not None:  # the answer applies only to the structure the plan was made for
            data["structural_version"] = tree.og.structural_version
    with tree._lock:
        _state(tree)["questions"].append(data)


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


_YES = {"yes", "y", "ok", "okay", "approve", "approved", "sure", "yep", "yeah", "proceed", "confirm", "confirmed",
        "lgtm", "agreed"}
_FILLER = {"go", "ahead", "please", "do", "it", "apply", "the", "this", "that", "change", "plan", "with", "fine"}


def approves(answer: str) -> bool:
    """A plain approval ("yes", "Yes, go ahead.", "ok", "approve", "y"). Anything else, including a
    question or a qualified answer ("yes but ...", "not yet"), is a refusal."""
    text = answer.strip().casefold()
    words = re.findall(r"[a-z']+", text)
    if not words or "?" in text or re.search(r"[^a-z' ,.!-]", text):
        return False
    return all(w in _YES or w in _FILLER for w in words) and any(w in _YES for w in words)


def _refuse(ctx: Ctx, plan: Plan, rule: str, detail: str) -> None:
    ctx.log.ours("restructure_checked", f"{plan.op}: {rule}"[:120], unit_id=plan.unit,
                 op=plan.op, plan_id=plan.id, passed=False, ok=False, decision="refuse",
                 rule=rule, stage="human", by=HUMAN, detail=detail, reason=plan.reason)


def answered(ctx: Ctx, questions: list[dict], answer: str | None = None) -> None:
    for question in questions:
        if alarm_id := question.get("alarm_id"):
            ctx.log.ours("alarm_resolved", "human answered the alarm", alarm_id=alarm_id,
                         by=HUMAN, action="answered")
        if answer is not None and question.get("source") == "restructure" and (data := question.get("plan")):
            from kernel import protocol
            from kernel.restructure import Plan

            plan = Plan(**data)
            og = tree_of(ctx).og
            asked, now = question.get("structural_version"), og.structural_version if og is not None else None
            if not approves(answer):
                _refuse(ctx, plan, "human_refused", "The human did not approve the change.")
            elif asked is None or now != asked:
                # S4 gap: the plan was built for an earlier structure. Applying it now could, for example,
                # retire a unit that has since gained a path. The next diagnosis proposes again.
                _refuse(ctx, plan, "structure_changed",
                        f"The org graph is at v{now}, not v{asked} as when the human was asked. Not applied.")
            else:
                protocol.submit(ctx, plan, decided_by=HUMAN)


def resume_restructures(ctx: Ctx) -> None:
    """Apply answers once the saved assignments and workspace have been restored."""
    if saved := ctx.checkpoint.pop("restructure_answer", None):
        answered(ctx, saved["questions"], saved["answer"])


def summary(ctx: Ctx) -> dict:
    tree = tree_of(ctx)
    with tree._lock:
        state = _state(tree)
        counts = {kind: state["types"][kind] for kind in TYPES}
        return {"total": sum(counts.values()), "by_type": counts, "suppressed": state["suppressed"]}
