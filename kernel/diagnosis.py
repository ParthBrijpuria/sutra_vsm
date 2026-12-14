"""S4 diagnosis of health signals. Try local recovery before proposing a graph change."""

from __future__ import annotations

import json
from collections import Counter
from importlib import import_module
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from adapters.base import Status
from kernel import alarms, config, health, loadmeter, oscillation, report, restructure, s4
from kernel.charter import _inline_refs
from kernel.functions import table_of
from kernel.orggraph import OrgGraph
from kernel.tree import tree_of
from kernel.unit import UnitStatus
from log.events import read_events

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx


class Fix(BaseModel):
    kind: Literal["re_prompt", "add_context", "raise_turns", "fix_test", "other"]
    note: str = Field(min_length=1, max_length=800)
    max_turns: int | None = Field(default=None, ge=1)


class Operation(BaseModel):
    op: Literal["split", "merge", "recharter", "reassign", "adjust_rights"]
    args: dict


class Diagnosis(BaseModel):
    kind: Literal["non_structural", "structural"]
    reason: str = Field(min_length=1, max_length=800)
    fix: Fix | None = None
    operation: Operation | None = None


SCHEMA = {**_inline_refs(Diagnosis.model_json_schema()), "title": "health_diagnosis"}


class SplitGroup(BaseModel):
    cid: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    title: str = ""
    owns: list[str]
    activities: list[str] = Field(default_factory=list)
    done_checks: list[str] = Field(default_factory=list)
    budget_usd: float = Field(default=0, ge=0, allow_inf_nan=False)


def _state(ctx: Ctx, events) -> dict:
    tree = tree_of(ctx)
    if "diagnosis" not in tree.extra:
        counts, fixed = Counter(), {}
        for event in events:
            if event.type != "diagnosis":
                continue
            counts[health.subject(event)] += 1
            if event.data.get("applied"):
                for signal in event.data["signals"]:
                    fixed[health.signal_key(signal)] = event.seq
        tree.extra["diagnosis"] = {
            "counts": counts, "fixed": fixed, "running": set(),
            "limit": config.load_engines()["health"]["max_diagnoses_per_unit"],
        }
    return tree.extra["diagnosis"]


def _graph(tree, unit_id: str, target: Ctx | None) -> dict:
    graph = (tree.og or OrgGraph(tree.root_id)).to_json()
    if target is not None:
        for unit in graph["units"]:
            if unit["unit_id"] != unit_id:
                continue
            remaining = target.ledger.left_usd()
            if remaining is not None:
                unit["budget"] = {"carved_usd": max(remaining, 0), "spent_usd": 0}
            if not unit["owns"] and target.delegation is not None:
                unit["owns"] = sorted({path for task in target.delegation.tg.tasks.values() for path in task.owns})
    return graph


def _plan(ctx: Ctx, graph: dict, unit_id: str, op: Operation, reason: str) -> restructure.Plan:
    args = op.args
    if op.op == "split":
        groups = TypeAdapter(list[SplitGroup]).validate_python(args["groups"])
        if len({g.cid for g in groups}) != len(groups):
            raise restructure.PlanError("split groups must have distinct IDs")
        return restructure.split(graph, unit_id, [g.model_dump() for g in groups], reason)
    if op.op == "merge":
        if args.get("into") == unit_id:
            raise restructure.PlanError("a unit cannot merge into itself")
        return restructure.merge(graph, unit_id, args.get("into"), reason)
    if op.op == "recharter":
        return restructure.recharter(graph, unit_id, args["charter"], reason)
    if op.op == "reassign":
        return restructure.reassign(graph, args["item"], args["kind"], unit_id, args["to"], args.get("owns"), reason)
    return restructure.adjust_rights(table_of(ctx).rows, unit_id, args["function"], args["level"], reason)


def _apply_local(ctx: Ctx, unit_id: str, fix: Fix) -> bool:
    tree = tree_of(ctx)
    table = table_of(ctx)
    if not fix.note.strip() or table.right(unit_id, "accepting_s4") != "decide":
        return False
    with tree._lock:
        target = tree.live.get(unit_id)
        note = f"S4 health diagnosis ({fix.kind}): {fix.note.strip()}"
        if fix.kind == "raise_turns":
            if target is None or fix.max_turns is None or table.right(unit_id, "budget_allocation") != "decide":
                return False
            with target._lock:
                limits = target.task.limits
                current = limits.max_turns
                remaining = target.ledger.left_turns()
                cap = min(fix.max_turns, remaining) if remaining is not None else fix.max_turns
                if current is None or cap <= current or target.ledger.refuse_reason():
                    return False
                # Update this unit's per-call cap. Its existing ledger still enforces the total.
                target.task = target.task.model_copy(update={"limits": limits.model_copy(update={"max_turns": cap})})
                target.notes.append(f"{note} Per-call turn cap is now {cap}.")
        elif target is not None:
            with target._lock:
                target.notes.append(note)
        else:
            pending = s4.retry_note(ctx, unit_id)
            s4.retry_note(ctx, unit_id, "\n".join(filter(None, [pending, note])))
    return True


def _context(ctx: Ctx, unit_id: str, target: Ctx | None, events: list, signals: list[dict]) -> dict:
    unit_events = [e for e in events if health.subject(e) == unit_id]
    charter = next((e.data["charter"] for e in reversed(unit_events) if e.type == "charter_set"), None)
    charter_path = (target or ctx).run_dir / "charter.json"
    if charter is None and target is not None and charter_path.is_file():
        charter = json.loads(charter_path.read_text(encoding="utf-8"))
    latest = next((e.data["report"] for e in reversed(unit_events)
                   if e.type in {"unit_report", "child_report"} and "report" in e.data), None)
    if latest is None:
        work = next((e.data for e in reversed(unit_events) if e.type == "worker_result"), {})
        checks = {e.data.get("name"): e.data for e in unit_events if e.type == "check_result"}
        latest = {"status": work.get("status"), "summary": work.get("summary"), "checks": list(checks.values()),
                  "spend": target.ledger.summary() if target else None}
    wanted = {seq for signal in signals for seq in signal["evidence"]}
    relevant = [{"seq": e.seq, "type": e.type, "unit_id": health.subject(e), "summary": e.summary,
                 "data": {k: v for k, v in e.data.items() if k in {
                     "type", "reason", "reasons", "detail", "status", "failure_cause", "passed", "checks", "spend",
                     "progress", "claimed", "actual", "interface", "from_unit", "to_unit", "pushed", "decisions"}}}
                for e in events if e.seq in wanted]
    compact = report.compact(latest)
    if "changed_count" in latest:  # child_report already carries a compact report
        compact = latest
    return {"charter": charter, "report": compact, "events": relevant[-24:]}


def _submit(ctx: Ctx, plan: restructure.Plan) -> None:
    try:
        protocol = import_module("kernel.protocol")
    except ModuleNotFoundError as error:
        if error.name != "kernel.protocol":
            raise
        return
    if submit := getattr(protocol, "protocol_submit", None):
        submit(ctx, plan)


def diagnose(ctx: Ctx, signals: list[dict]) -> dict:
    """Diagnose one unit's signal batch. Structural results carry a pure Plan as a dict."""
    from kernel.unit_runner import UnitStop

    if not signals or ctx.cancel.is_set() or alarms.pending(ctx) or not ctx.gate.is_open():
        return {}
    unit_id = signals[0]["unit_id"]
    if any(signal["unit_id"] != unit_id for signal in signals):
        raise ValueError("a diagnosis batch must cover one unit")
    tree = tree_of(ctx)
    with tree._lock:
        events = read_events(ctx.log.path)
        state = _state(ctx, events)
        if unit_id in state["running"] or state["counts"][unit_id] >= state["limit"]:
            return {}
        turns = ctx.ledger.left_turns()
        if ctx.ledger.refuse_reason() or (turns is not None and turns < 2):
            return {}
        remaining = oscillation.limits()["max_usd"] - loadmeter.restructuring(events)["cost_usd"]
        if remaining <= 0:
            return {}
        unit_usd = ctx.ledger.left_usd()
        reserve_usd = remaining if unit_usd is None else min(remaining, unit_usd)
        state["counts"][unit_id] += 1
        state["running"].add(unit_id)
        target = tree.live.get(unit_id)
        fixed = state["fixed"].copy()
    data = {"unit_id": unit_id, "signals": signals, "by": ctx.unit_id}
    outcome = {"kind": "unavailable"}
    try:
        # A new symptom must follow a work or task call after the local fix was recorded.
        persistent = []
        for signal in signals:
            after = fixed.get(health.signal_key(signal))
            latest_evidence = max(signal["evidence"], default=-1)
            # A new attempt after the fix: a work/task call, or a delegated task started (its own evidence).
            if after is not None and any(health.subject(e) == unit_id and after < e.seq <= latest_evidence and (
                    (e.type == "call_started" and e.data.get("purpose") in {"work", "task"})
                    or e.type == "task_started") for e in events):
                persistent.append(signal)
        graph = _graph(tree, unit_id, target)
        prompt = {**data, **_context(ctx, unit_id, target, events, signals), "org_units": graph["units"],
                  "persistent_signals": persistent}
        try:
            _, result = ctx.call("diagnosis", "diagnosis", json.dumps(prompt, ensure_ascii=False), schema=SCHEMA,
                                 workdir=ctx.sandbox.work, reserve_usd=reserve_usd)
        except UnitStop as stop:
            if stop.status not in {UnitStatus.over_budget, UnitStatus.timed_out}:
                raise
            return outcome
        if result.status != Status.ok:
            return outcome
        try:
            diagnosis = Diagnosis.model_validate(result.structured)
        except ValidationError:
            return outcome
        outcome = diagnosis.model_dump(exclude_none=True)
        if diagnosis.kind == "non_structural" and diagnosis.fix is not None:
            outcome["applied"] = _apply_local(ctx, unit_id, diagnosis.fix)
        elif diagnosis.kind == "structural" and diagnosis.operation is not None:
            if not persistent:
                outcome["withheld"] = "No signal persisted after a local fix and another work attempt."
            else:
                try:
                    plan = _plan(ctx, _graph(tree, unit_id, target), unit_id, diagnosis.operation, diagnosis.reason)
                except (KeyError, TypeError, ValueError) as error:
                    outcome["withheld"] = str(error)
                else:
                    outcome["plan"] = plan.as_dict()
        return outcome
    finally:
        log = tree.log.for_unit(unit_id, (tree.units.get(unit_id) or {}).get("parent"))
        event = log.ours("diagnosis", f"{unit_id}: {outcome['kind']}", **data, **outcome)
        with tree._lock:
            if outcome.get("applied"):
                for signal in signals:
                    state["fixed"][health.signal_key(signal)] = event.seq
            state["running"].remove(unit_id)
        if "plan" in outcome:  # the protocol logs restructure_proposed and every check after it
            _submit(ctx, plan)


def poll(ctx: Ctx) -> None:
    batches = {}
    for signal in health.check(ctx):
        batches.setdefault(signal["unit_id"], []).append(signal)
    for signals in batches.values():
        diagnose(ctx, signals)
