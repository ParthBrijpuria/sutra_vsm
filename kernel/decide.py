"""S3 and S5 policy for S4's restructuring proposals."""

from __future__ import annotations

from collections import defaultdict
from math import isfinite
from typing import TYPE_CHECKING

from pydantic import ValidationError

from kernel import alarms, s5
from kernel.charter import Charter
from kernel.child import parent_charter
from kernel.functions import HUMAN, table_of
from kernel.restructure import LEVELS
from kernel.tree import tree_of

if TYPE_CHECKING:
    from kernel.restructure import Plan
    from kernel.unit_runner import Ctx

FUNCTION_BY_OP = {"split": "creating_children", "merge": "creating_children", "reassign": "budget_allocation",
                  "promote": "creating_children"}


def _affordability(tree, plan: Plan) -> str:
    outgoing: dict[str, float] = defaultdict(float)
    for move in plan.moves:
        if move["kind"] != "budget":
            continue
        amount = move["item"]
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or not isfinite(amount) or amount < 0:
            return "A budget move must be a finite, nonnegative amount."
        outgoing[move["from"]] += amount
    for uid, amount in outgoing.items():
        live = tree.live.get(uid)
        if live is not None:
            remaining = live.ledger.left_usd()
            if remaining is None:  # a live ledger without a USD ceiling
                continue
        else:
            row = tree.og.units.get(uid, {}) if tree.og is not None else {}
            budget = row.get("budget") or {}
            remaining = (budget.get("carved_usd") or 0.0) - (budget.get("spent_usd") or 0.0)
        if amount > max(0.0, remaining) + 1e-9:
            return f"{uid} would move ${amount:.4f} but has only ${max(0.0, remaining):.4f} available."
    return ""


def _running_work(tree, units: set[str]) -> str:
    with tree._lock:
        live = dict(tree.live)
        paused = (tree.extra.get("checkpoints") or {}).get("paused", {})
        for uid in paused:
            if units.intersection(tree.path(uid)) or any(uid in tree.path(unit) for unit in units):
                return f"A checkpoint already covers {uid}."

    # Engine calls can drain at a checkpoint. An in-flight workspace merge must finish
    # before a restructure can be proposed against the resulting state.
    if tree.cancel.is_set():
        return "The run has been cancelled."
    for uid, unit in live.items():
        in_scope = bool(units.intersection(tree.path(uid)))
        if in_scope and unit.cancel.is_set():
            return f"{uid} cannot reach a checkpoint after cancellation."
        merging_into_parent = any(tree.units.get(child, {}).get("parent") == uid for child in units)
        locks = []
        if in_scope:
            locks.extend((getattr(unit.delegation, "merge_lock", None), getattr(unit.box_watch, "lock", None)))
        if in_scope or merging_into_parent:
            locks.append(getattr(unit.org, "merge_lock", None))
        for lock in locks:
            if lock is None:
                continue
            if getattr(lock, "_is_owned", lambda: False)() or not lock.acquire(blocking=False):
                return f"{uid} has a merge or copy-back in progress."
            lock.release()
    return ""


def _common_scope(table, unit: str | None, affected: set[str]) -> str | None:
    paths = []
    for subject in affected:
        uid = subject
        path = set()
        while uid in table.rows:
            path.add(uid)
            uid = table.rows[uid]["parent"]
        paths.append(path)
    while unit in table.rows:
        if all(unit in path for path in paths):
            return unit
        unit = table.rows[unit]["parent"]
    return None


def parent_takes_over(ctx: Ctx, unit: str, current: Charter, candidate: Charter) -> set[str]:
    """A parent may take over checks already in its own charter."""
    org = ctx.org
    if org is None or tree_of(ctx).og.units[unit]["parent"] != ctx.unit_id:
        return set()
    dropped = [check for check in current.done_checks if check not in candidate.done_checks]
    kept = [check for check in current.done_checks if check not in dropped]
    if (candidate.done_checks and candidate.done_checks == kept
            and all(check in org.charter.done_checks for check in dropped)):
        return {check.id for check in dropped}
    return set()


def _charter_policy(ctx: Ctx, plan: Plan, *, approved: bool = False) -> tuple[str, str, str]:
    tree = tree_of(ctx)
    current_ctx = tree.live.get(plan.unit)
    parent_id = table_of(ctx).rows.get(plan.unit, {}).get("parent")
    manager = tree.live.get(parent_id)
    spec = getattr(getattr(manager, "org", None), "specs", {}).get(plan.unit.rsplit(".", 1)[-1])
    current = spec.charter if spec is not None else None
    if current is None and current_ctx is not None:
        current = parent_charter(current_ctx)
    data = plan.charter or {}
    goal = current.goal if current is not None else None
    if current is None:
        return "refuse", "current_charter", f"No current charter is available for {plan.unit}."
    try:
        # A recharter names the fields it changes; the protocol applies them over the current charter.
        candidate = Charter.model_validate({**current.model_dump(), **data})
    except ValidationError:
        return "refuse", "invalid_charter", "The recharter doesn't make a valid charter."
    if candidate.decision_rights != current.decision_rights or candidate.budget != current.budget:
        return "refuse", "preserve_charter", "Charter changes must preserve the recorded rights and budget."
    if not approved and candidate.goal != goal:
        return "human", "goal_change", f"Approve changing {plan.unit}'s goal to {candidate.goal!r}?"
    for field in ("constraints", "out_of_scope", "done_checks"):
        if not approved and any(item not in getattr(candidate, field) for item in getattr(current, field)):
            if field == "done_checks" and parent_takes_over(ctx, plan.unit, current, candidate):
                continue
            return "human", "preserve_charter", f"Approve removing or changing {plan.unit}'s {field.replace('_', ' ')}?"
    sources = spec.sources if spec is not None else [check.source_trace for check in current.done_checks]
    if not sources and plan.unit == tree.root_id and tree.goal:
        sources = [tree.goal]
    if not s5.check_charter(ctx, plan.unit, candidate, sources):
        return "refuse", "original_goal", "The proposed charter does not trace to the original goal."
    return "apply", "quality_bar", ""


def _rule(ctx: Ctx, plan: Plan, *, approved: bool = False) -> tuple[str, str, str, str]:
    tree = tree_of(ctx)
    affected = {plan.unit, *plan.affected}
    if detail := _affordability(tree, plan):
        return "refuse", ctx.unit_id, "budget_allocation", detail
    if detail := _running_work(tree, affected):
        return "refuse", ctx.unit_id, "checkpoint", detail

    table = table_of(ctx)
    scope = _common_scope(table, plan.unit, affected)
    if plan.op == "recharter":
        decision, function, detail = _charter_policy(ctx, plan, approved=approved)
        if decision != "apply":
            return decision, HUMAN if decision == "human" else ctx.unit_id, function, detail
    elif plan.op == "adjust_rights":
        rights = plan.rights or {}
        function = rights.get("function")
        row = table.rows.get(plan.unit, {})
        before, after = table.right(plan.unit, function), rights.get("to")
        if function not in row.get("rights", {}) or after not in LEVELS or rights.get("from") != before:
            return "refuse", ctx.unit_id, "stale_rights", "The proposed rights change does not match the current row."
        if LEVELS.index(after) < LEVELS.index(before):
            scope = row["parent"]  # a widening must be authorized above the target unit
    else:
        function = FUNCTION_BY_OP.get(plan.op)
        if function is None:
            return "refuse", ctx.unit_id, "operation", f"Unknown restructuring operation {plan.op!r}."

    owner = table.owner_for(scope, function) if scope is not None else HUMAN
    if approved:
        return "apply", HUMAN, function, f"The human approved {plan.op} for {plan.unit}."
    if owner == HUMAN:
        return "human", HUMAN, function, f"Approve {plan.op} for {plan.unit}? It requires {function} authority."
    return "apply", owner, function, f"{owner} may decide {function} for this change."


def decide(ctx: Ctx, plan: Plan, *, decided_by: str | None = None) -> dict[str, str]:
    """Return and log the decision. The protocol owns applying an approved plan."""
    decision, by, rule, detail = _rule(ctx, plan, approved=decided_by == HUMAN)
    result = {"decision": decision, "by": by, "rule": rule, "detail": detail}
    ctx.log.ours("restructure_checked", f"{plan.op}: {decision} ({rule})", unit_id=plan.unit, op=plan.op,
                 plan_id=plan.id, stage="authority",
                 ok=decision == "apply", **result)
    if decision == "human":
        alarms.ask_human(ctx, detail, source="restructure", plan=plan)
    return result


def check(ctx: Ctx, plan: Plan, *, decided_by: str | None = None) -> tuple[bool, str, str]:
    result = decide(ctx, plan, decided_by=decided_by)
    return result["decision"] == "apply", result["rule"], result["detail"]


def register(checks_list: list) -> None:
    checks_list.append(check)
