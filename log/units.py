"""Fold a run's common events into its unit (Stage 1+). Used by the index, `vsm show` and the UI,
so the events stay the only source of truth. Stage 0 runs have no unit: fold_unit returns None."""

from __future__ import annotations

from log.events import Event

PURPOSE_VSM = {"charter": "S5", "work": "S1", "review": "S3*"}


# Charter field names: Stage 1 wrote deliverable / for_whom / source; Stage 2 writes the plan's
# transformation / customer / source_trace. Folded charters carry both, so every reader works
# on every run.
_ALIASES = (("transformation", "deliverable"), ("customer", "for_whom"))


def _both_names(item: dict) -> dict:
    item = dict(item)
    src = item.get("source_trace", item.get("source"))
    if src is not None:
        item["source_trace"] = item["source"] = src
    return item


def normalize_charter(c: dict | None) -> dict | None:
    if not c:
        return c
    c = dict(c)
    for new, old in _ALIASES:
        val = c.get(new, c.get(old))
        c[new] = c[old] = val
    for k in ("done_checks", "constraints"):
        c[k] = [_both_names(x) for x in c.get(k) or []]
    for d in c["done_checks"]:
        d.setdefault("test_idea", d.get("text"))
        d.setdefault("text", d.get("test_idea"))
    return c


def fold_unit(events: list[Event]) -> dict | None:
    start = next((e for e in events if e.type == "unit_started"), None)
    if start is None:
        return None
    unit: dict = {
        "unit_id": start.data.get("unit_id") or start.unit_id, "parent_unit_id": start.data.get("parent_unit_id"),
        "goal": start.data.get("goal"), "budget": start.data.get("budget") or {},
        "max_rework": start.data.get("max_rework"), "roles": start.data.get("roles") or {},
        "status": "running", "charter": None, "invented_scope": [], "questions": [], "answers": [],
        "calls": [], "checks": [], "findings": [], "verdicts": [], "guard_blocks": [], "mismatches": [],
        "worker_results": [], "rework_rounds": 0, "report": None, "ledger": [], "gap_planted": None,
        "work_mode": None,  # Stage 2: {mode, reason, requested, inputs}; None on older runs (= execute)
        "plan_proposals": [],  # Stage 2: each planner answer {round, errors, width, tasks}
        "taskgraph": None,  # Stage 2: the accepted plan (node-link graph + live statuses)
    }
    calls: dict[str, dict] = {}
    for e in events:
        d = e.data
        if e.type == "call_started":
            c = {"call_id": e.call_id, "purpose": d.get("purpose"), "vsm": PURPOSE_VSM.get(d.get("purpose")),
                 "round": d.get("round", 0), "role": d.get("role"), "engine": d.get("engine"),
                 "model": d.get("model"), "resumes": d.get("resumes"), "raw_log": d.get("raw_log"),
                 "started_at": e.time, "first_seq": e.seq, "status": "running", "budget_left_usd": d.get("budget_left_usd")}
            calls[e.call_id] = c
            unit["calls"].append(c)
        elif e.type == "call_finished" and e.call_id in calls:
            c = calls[e.call_id]
            c.update(status=d.get("status"), cost_usd=d.get("cost_usd"), tokens=d.get("tokens"), turns=d.get("turns"),
                     duration_s=d.get("duration_s"), session_id=d.get("session_id"), finished_at=e.time,
                     last_seq=e.seq, model=d.get("model") or c["model"])
            if d.get("ledger"):
                unit["ledger"].append(d["ledger"])
        elif e.type == "plan_proposed":
            unit["plan_proposals"].append({"round": d.get("round"), "errors": d.get("errors") or [],
                                           "width": d.get("width"), "tasks": len((d.get("plan") or {}).get("tasks") or [])})
        elif e.type == "plan_accepted":
            unit["taskgraph"] = d.get("taskgraph")
        elif e.type == "work_mode_chosen":
            unit["work_mode"] = {k: d.get(k) for k in ("mode", "reason", "requested", "inputs")}
        elif e.type == "charter_set":
            unit["charter"] = normalize_charter(d.get("charter"))
        elif e.type == "invented_scope":
            unit["invented_scope"] += [_both_names(x) for x in d.get("removed") or []]
        elif e.type == "needs_human":
            unit["questions"] = d.get("questions") or []
        elif e.type == "human_answer":
            unit["answers"].append(d.get("answer"))
        elif e.type == "worker_result":
            unit["worker_results"].append({k: d.get(k) for k in ("round", "status", "summary", "claims", "call_id")})
        elif e.type == "check_result":
            unit["checks"].append({k: d.get(k) for k in ("round", "name", "passed", "detail")})
        elif e.type == "review_findings":
            unit["findings"].append({"round": d.get("round"), "findings": d.get("findings") or [],
                                     "summary": d.get("summary")})
        elif e.type == "audit_verdict":
            unit["verdicts"].append({k: d.get(k) for k in ("round", "passed", "reasons", "review_skipped")})
        elif e.type == "rework_sent":
            unit["rework_rounds"] = max(unit["rework_rounds"], d.get("round") or 0)
        elif e.type == "guard_blocked":
            unit["guard_blocks"].append({"kind": d.get("kind"), "reason": d.get("reason"), "seq": e.seq})
        elif e.type == "report_mismatch":
            unit["mismatches"].append({k: d.get(k) for k in ("kind", "claimed", "actual")})
        elif e.type == "gap_planted":
            unit["gap_planted"] = {"done_check": d.get("done_check"), "files": d.get("files")}
        elif e.type == "unit_report":
            unit["report"] = d.get("report")
        elif e.type == "unit_finished":
            unit["status"] = d.get("status")
        elif e.type == "run_resumed":
            unit["status"] = "running"
    spent = [c.get("cost_usd") for c in unit["calls"] if c.get("cost_usd") is not None]
    unit["spent_usd"] = round(sum(spent), 6) if spent else 0.0
    unit["spent_turns"] = sum(c.get("turns") or 0 for c in unit["calls"])
    return unit
