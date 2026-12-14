"""Event-triggered proposals, bounded by code and arbitrated by S5."""

from __future__ import annotations

import json
import os
from collections import defaultdict
from pathlib import Path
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
REQUIREMENTS_FILE = "requirements.jsonl"


def _state(tree):
    state = tree.extra.get("s4")
    if state is None:
        settings = config.load_engines().get("s4") or {}
        state = tree.extra["s4"] = {
            "limit": max(0, int(settings.get("max_proposals_per_unit", 2))),
            "counts": defaultdict(int), "observations": defaultdict(list), "requirements": defaultdict(list),
            "retry_notes": {}, "audits": {}, "requirement_offset": 0,
        }
        for event in read_events(tree.log.path):
            if event.type == "s4_triggered":
                state["counts"][event.data["unit_id"]] += 1
            elif event.type == "requirement_received":
                state["requirement_offset"] = event.data["offset"]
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


def append_requirement(run_dir: Path, text: str) -> None:
    """Append one complete record to an existing run's requirement inbox."""
    text = text.strip()
    if not text or len(text) > 2000:
        raise ValueError("requirement text must have 1 to 2000 characters")
    record = (json.dumps({"text": text}, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(run_dir / REQUIREMENTS_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0))
    try:
        if os.write(fd, record) != len(record):
            raise OSError("incomplete requirement write")
    finally:
        os.close(fd)


def submit_requirement(run_id: str, text: str) -> None:
    from log.units import fold_unit
    events = read_events(config.LOGS / f"{run_id}.events.jsonl")
    unit = fold_unit(events)
    if not unit or unit["status"] != "running":
        raise ValueError("the run is not running")
    append_requirement(config.RUNS / run_id, text)


def _file_requirements(ctx: Ctx, state: dict):
    try:
        inbox = (ctx.run_dir / REQUIREMENTS_FILE).open("rb")
    except FileNotFoundError:
        return
    with inbox:
        inbox.seek(state["requirement_offset"])
        while (line := inbox.readline()).endswith(b"\n"):
            offset = inbox.tell()
            state["requirement_offset"] = offset
            try:
                text = json.loads(line)["text"]
                valid = isinstance(text, str) and 0 < len(text.strip()) <= 2000
            except (ValueError, TypeError, KeyError):
                valid = False
            ctx.log.ours("requirement_received", "Requirement inbox read", offset=offset, valid=valid)
            if valid:
                yield {"text": text}


def requirements(ctx: Ctx, charter: Charter) -> None:
    from itertools import chain
    tree = tree_of(ctx)
    with tree._lock:
        state = _state(tree)
        events = state["requirements"].pop(ctx.unit_id, [])
    external = _file_requirements(ctx, state) if ctx.unit_id == tree.root_id else ()
    for event in chain(events, external):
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
    children = [{"child_id": cid, "title": child.title, "budget_usd": child.usd,
                 "done_checks": [d.id for d in child.charter.done_checks]}
                for cid, child in getattr(ctx.org, "specs", {}).copy().items()]
    data = {"charter": charter.model_dump(), "original_goal": tree.goal, "owned_paths": ctx.owns,
            "report": report, "trigger": trigger, "events": events, "registry": registry_for(ctx),
            "children": children}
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
    if decision == "accept" and proposal.action == "change_approach" and (note := proposal.details.note.strip()):
        return f"S4 advice accepted by S5: {note}"
    return ""
