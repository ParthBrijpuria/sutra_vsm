"""Event-triggered proposals, bounded by code and arbitrated by S5."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING

from pydantic import ValidationError

from adapters.base import Status
from kernel import alarms, config, s5
from kernel.charter import _inline_refs
from kernel.tree import tree_of
from log.events import read_events

if TYPE_CHECKING:
    from kernel.charter import Charter
    from kernel.unit_runner import Ctx

SCHEMA = _inline_refs(s5.Proposal.model_json_schema())
SCHEMA["title"] = "s4_proposal"


def _state(tree):
    state = tree.extra.get("s4")
    if state is None:
        settings = config.load_engines().get("s4") or {}
        state = tree.extra["s4"] = {
            "limit": max(0, int(settings.get("max_proposals_per_unit", 2))),
            "counts": defaultdict(int), "observations": defaultdict(list), "requirements": defaultdict(list),
            "retry_notes": {}, "audits": {},
        }
        for event in read_events(tree.log.path):
            if event.type == "s4_triggered":
                state["counts"][event.data["unit_id"]] += 1
    return state


def enqueue_requirement_change(ctx: Ctx, text: str, *, unit_id: str | None = None) -> None:
    """Kernel entry point for a human change received while a unit is running."""
    tree = tree_of(ctx)
    target = unit_id or tree.root_id
    with tree._lock:
        if target not in tree.units:
            raise ValueError(f"unknown unit {target}")
        text = text.strip()
        if text:
            _state(tree)["requirements"][target].append({"text": text[:2000]})


def requirements(ctx: Ctx, charter: Charter) -> None:
    tree = tree_of(ctx)
    with tree._lock:
        state = tree.extra.get("s4")
        events = state["requirements"].pop(ctx.unit_id, []) if state else []
    for event in events:
        note = _propose(ctx, charter, "requirement_change", [event])
        if note:
            with ctx._lock:
                ctx.notes.append(note)


def audit_feedback(ctx: Ctx, charter: Charter, passed: bool, checks: list[dict], findings: list[dict]) -> str:
    event = {"passed": passed,
             "failed_checks": [{"name": c["name"], "detail": str(c.get("detail", ""))[:300]}
                               for c in checks if not c["passed"]][:12],
             "findings": [str(f.get("what", ""))[:300] for f in findings][:8]}
    tree = tree_of(ctx)
    with tree._lock:
        _state(tree)["audits"][ctx.unit_id] = event
    requirements(ctx, charter)
    return "" if passed else _observe(ctx, charter, "audit_failures", "", event, threshold=2)


def interface_feedback(ctx: Ctx, charter: Charter, name: str, accepted: bool, reason: str, *, missing: bool) -> str:
    if accepted:
        return ""
    event = {"interface": name[:200], "reason": reason[:300]}
    if missing:
        return _observe(ctx, charter, "missing_dependency", name, event)
    return _observe(ctx, charter, "proposal_rejected", name, event, threshold=2)


def missing_dependency(ctx: Ctx, charter: Charter, key: str, detail: str) -> str:
    return _observe(ctx, charter, "missing_dependency", key, {"dependency": key, "detail": detail[:300]})


def retry_note(ctx: Ctx, unit_id: str, note: str = "") -> str:
    """Carry advice across the end of a child's attempt to its parent's retry."""
    tree = tree_of(ctx)
    with tree._lock:
        pending = _state(tree)["retry_notes"]
        if note:
            pending[unit_id] = note
            return ""
        return pending.pop(unit_id, "")


def _observe(ctx: Ctx, charter: Charter, trigger: str, key: str, event: dict, *, threshold: int = 1) -> str:
    tree = tree_of(ctx)
    with tree._lock:
        state = _state(tree)
        events = state["observations"][ctx.unit_id, trigger, key]
        # One call when this condition first reaches its threshold.
        if len(events) >= threshold:
            return ""
        events.append(event)
        if len(events) < threshold:
            return ""
        evidence = list(events)
    if trigger == "audit_failures":
        alarms.signal(ctx, "blocked", "The unit's audit failed twice", action="retry rules apply")
    return _propose(ctx, charter, trigger, evidence)


def registry_for(ctx: Ctx) -> list[dict]:
    from kernel.child import REGISTRY_FILE
    reg = getattr(ctx.org, "registry", None) or getattr(ctx.delegation, "ifaces", None)
    items = reg.as_list() if reg is not None else []
    if ctx.parent_unit_id:
        path = ctx.sandbox.work / REGISTRY_FILE
        try:
            if path.stat().st_size <= 64_000:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data.get("interfaces"), list):
                    items.extend(data["interfaces"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return items


def _propose(ctx: Ctx, charter: Charter, trigger: str, events: list[dict]) -> str:
    alarms.check_pause(ctx)
    if ctx.cancel.is_set():
        return ""
    tree = tree_of(ctx)
    with tree._lock:
        state = _state(tree)
        n = state["counts"][ctx.unit_id] + 1
        if n > state["limit"]:
            return ""
        state["counts"][ctx.unit_id] = n
        audit = state["audits"].get(ctx.unit_id)
    ctx.log.ours("s4_triggered", f"S4: {trigger}", unit_id=ctx.unit_id, trigger=trigger, events=events)
    report = {"unit_id": ctx.unit_id, "spend": ctx.ledger.summary(), "audit": audit,
              "open_issues": events if trigger != "requirement_change" else []}
    data = {"charter": charter.model_dump(), "original_goal": tree.goal, "owned_paths": ctx.owns,
            "report": report, "trigger": trigger, "events": events, "registry": registry_for(ctx)}
    _, result = ctx.call("s4", "s4", json.dumps(data, ensure_ascii=False), schema=SCHEMA, workdir=ctx.sandbox.work)
    if result.status != Status.ok:
        return ""
    try:
        proposal = s5.Proposal.model_validate(result.structured)
    except ValidationError:
        return ""
    ctx.log.ours("s4_proposal", f"S4: {proposal.action}", unit_id=ctx.unit_id, n=n, **proposal.model_dump())
    decision = s5.arbitrate(ctx, charter, proposal)
    if decision == "human":
        alarms.ask_human(ctx, proposal.why, source="s5")
        alarms.check_pause(ctx)
    if decision == "accept" and (note := proposal.details.note.strip()):
        return f"S4 advice accepted by S5: {note}"
    return ""
