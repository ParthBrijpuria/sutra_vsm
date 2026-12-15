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


def fold_unit(events: list[Event], unit_id: str | None = None) -> dict | None:
    """Fold one unit. With Stage 3 a run log holds the root and its children: by default the
    root (the first unit started) is folded, each child is folded into `children`, and the
    root's unfold events into `org`."""
    start = next((e for e in events if e.type == "unit_started" and (unit_id is None or
                                                                       (e.data.get("unit_id") or e.unit_id) == unit_id)),
                 None)
    if start is None:
        return None
    uid = start.data.get("unit_id") or start.unit_id
    everything = events
    events = [e for e in events if e.unit_id in (uid, None)]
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
        # Stage 2 (delegate runs): per task, worker lanes, S2 coordination, integration, load meter
        "tasks": {},  # task_id -> {status, worker, cause, by, runs: [...], reads_outside: [...], checks: [...]}
        "lanes": [],  # [{worker, task_id, attempt, kind, start, end, status, cost_usd, call_id}]
        "s2": {"interfaces": [], "interfaces_version": 1, "proposals": [], "ownership_blocks": [], "merges": [],
               "conflicts": []},
        "integration": [],  # [{round, fix_tasks: [{task_id, problems}]}]
        "load": None,  # kernel/loadmeter.compute(events); None for execute runs
    }
    calls: dict[str, dict] = {}
    for e in events:
        d = e.data
        if e.type == "call_started":
            c = {"call_id": e.call_id, "purpose": d.get("purpose"), "vsm": PURPOSE_VSM.get(d.get("purpose")),
                 "round": d.get("round", 0), "role": d.get("role"), "engine": d.get("engine"),
                 "model": d.get("model"), "resumes": d.get("resumes"), "raw_log": d.get("raw_log"),
                 "started_at": e.time, "first_seq": e.seq, "status": "running", "budget_left_usd": d.get("budget_left_usd"),
                 "task_id": e.task_id, "worker": e.worker}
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
            tg = d.get("taskgraph") or {}
            unit["s2"]["interfaces"] = tg.get("interfaces") or []
            for n in (tg.get("graph") or {}).get("nodes") or []:
                t = unit["tasks"].setdefault(n["id"], {"status": "pending", "worker": None, "runs": [],
                                                        "reads_outside": [], "checks": []})
                if d.get("replan") and n.get("status") == "done":
                    t["status"] = "done"
        elif e.type == "task_status" and e.task_id:
            t = unit["tasks"].setdefault(e.task_id, {"status": "pending", "worker": None, "runs": [], "reads_outside": [],
                                                      "checks": []})
            t["status"] = d.get("status")
            for k in ("worker", "cause", "by"):
                if d.get(k) is not None:
                    t[k] = d[k]
        elif e.type == "task_started" and e.task_id:
            t = unit["tasks"].setdefault(e.task_id, {"status": "running", "worker": None, "runs": [], "reads_outside": [],
                                                      "checks": []})
            run = {"attempt": d.get("attempt"), "kind": d.get("kind"), "worker": e.worker, "start": e.time, "end": None,
                   "status": "running", "cause": None, "cost_usd": 0.0, "duration_s": 0.0, "call_ids": [],
                   "packet": d.get("packet"), "reserve_usd": d.get("reserve_usd")}
            t["runs"].append(run)
            unit["lanes"].append({"worker": e.worker, "task_id": e.task_id, "attempt": d.get("attempt"),
                                  "kind": d.get("kind"), "start": e.time, "end": None, "status": "running",
                                  "cost_usd": 0.0})
        elif e.type == "task_finished" and e.task_id and unit["tasks"].get(e.task_id, {}).get("runs"):
            run = unit["tasks"][e.task_id]["runs"][-1]
            run.update(end=e.time, status=d.get("status"), cause=d.get("failure_cause"), summary=d.get("summary"),
                       question=d.get("question"), proposal=d.get("proposal"))
            run["cost_usd"] = round(run["cost_usd"] + (d.get("cost_usd") or 0.0), 6)
            run["duration_s"] = round(run["duration_s"] + (d.get("duration_s") or 0.0), 2)
            run["call_ids"].append(d.get("call_id"))
            lane = next((l for l in reversed(unit["lanes"]) if l["task_id"] == e.task_id), None)
            if lane:
                lane.update(end=e.time, status=d.get("status"), cost_usd=run["cost_usd"])
        elif e.type == "task_check" and e.task_id:
            t = unit["tasks"].get(e.task_id)
            if t is not None:
                t["checks"].append({"round": d.get("round"), "passed": d.get("passed"), "checks": d.get("checks") or []})
                if t["runs"]:
                    t["runs"][-1]["end"] = e.time
                    t["runs"][-1]["check_passed"] = d.get("passed")
                lane = next((l for l in reversed(unit["lanes"]) if l["task_id"] == e.task_id), None)
                if lane:
                    lane.update(end=e.time, status="done" if d.get("passed") else "check_failed")
        elif e.type == "read_outside_packet" and e.task_id in unit["tasks"]:
            unit["tasks"][e.task_id]["reads_outside"].append(d.get("path"))
        elif e.type == "interface_proposed":
            unit["s2"]["proposals"].append({"task_id": e.task_id, "interface": d.get("interface"),
                                            "proposal": d.get("proposal"), "accept": None, "reason": None,
                                            "requeued": []})
        elif e.type == "interface_decided":
            p = next((p for p in reversed(unit["s2"]["proposals"]) if p["interface"] == d.get("interface")
                      and p["accept"] is None), None)
            if p:
                p.update(accept=d.get("accept"), reason=d.get("reason"), requeued=d.get("requeued") or [],
                         stale=d.get("stale") or [])
            unit["s2"]["interfaces_version"] = d.get("interfaces_version") or unit["s2"]["interfaces_version"]
            now = d.get("interface_now")
            if now:
                unit["s2"]["interfaces"] = [now if i.get("name") == now.get("name") else i for i in unit["s2"]["interfaces"]]
        elif e.type == "merge_done":
            unit["s2"]["merges"].append({"task_id": e.task_id, "files": d.get("files") or []})
        elif e.type == "merge_conflict":
            unit["s2"]["conflicts"].append({"task_id": e.task_id, "files": d.get("files") or []})
        elif e.type == "integration_round":
            unit["integration"].append({"round": d.get("round"), "fix_tasks": d.get("fix_tasks") or [],
                                        "skipped": d.get("skipped") or []})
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
            unit["guard_blocks"].append({"kind": d.get("kind"), "reason": d.get("reason"), "seq": e.seq,
                                         "task_id": e.task_id, "worker": e.worker})
            if d.get("kind") == "ownership":
                unit["s2"]["ownership_blocks"].append({"task_id": e.task_id, "worker": e.worker,
                                                       "problems": d.get("problems") or []})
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
    from kernel.loadmeter import compute as load_compute
    unit["load"] = load_compute(events)
    kids = [e.data.get("unit_id") for e in events if e.type == "unit_created"]
    unit["children"] = [c for k in dict.fromkeys(kids) if (c := fold_unit(everything, k)) is not None]
    unit["org"] = fold_org(events) if kids or any(e.type == "unfold_decision" for e in events) else None
    spent = [c.get("cost_usd") for c in unit["calls"] if c.get("cost_usd") is not None]
    unit["spent_usd"] = round(sum(spent), 6) if spent else 0.0
    unit["spent_turns"] = sum(c.get("turns") or 0 for c in unit["calls"])
    return unit


def fold_org(events: list[Event]) -> dict:
    """Stage 3: the root's unfold story (the UI contract; keys are only ever added).
    orggraph      the latest org graph {version, units, channels}
    activities    the accepted activity graph; activity_proposals each modeller answer
    drivers       {drivers: [...], coupling: {...}}
    decision      unfold_decision data: candidates (rules, terms, score), chosen, reason
    registry      {version, interfaces, history, proposals, notified}
    commitments   unit_id -> [samples]; renegotiations [...]
    children      unit_id -> {title, owns, attempts, carved, spent, returned, status, report, trust}
    spot_checks   [...]; integration [...]"""
    org: dict = {"orggraph": None, "activities": None, "activity_proposals": [], "drivers": None, "decision": None,
                 "registry": {"version": 0, "interfaces": [], "history": [], "proposals": [], "notified": []},
                 "commitments": {}, "renegotiations": [], "children": {}, "spot_checks": [], "integration": []}
    kids = org["children"]

    def kid(uid):
        return kids.setdefault(uid, {"unit_id": uid, "title": None, "owns": [], "attempts": 0, "carved_usd": 0.0,
                                     "spent_usd": 0.0, "returned_usd": 0.0, "status": "running", "report": None,
                                     "trust": "normal"})
    for e in events:
        d = e.data
        if e.type == "orggraph_version":
            org["orggraph"] = d.get("orggraph")
        elif e.type == "activities_proposed":
            org["activity_proposals"].append({"round": d.get("round"), "errors": d.get("errors") or [],
                                              "count": len(d.get("activities") or [])})
        elif e.type == "activities_accepted":
            org["activities"] = d.get("activities")
        elif e.type == "drivers_set":
            org["drivers"] = {"drivers": d.get("drivers") or [], "coupling": d.get("coupling") or {}}
        elif e.type == "unfold_decision":
            org["decision"] = {k: d.get(k) for k in ("candidates", "chosen", "reason", "inputs", "requested")}
        elif e.type == "registry_version":
            r = org["registry"]
            r.update(version=d.get("version"), interfaces=d.get("interfaces") or [])
            r["history"].append({"version": d.get("version"), "reason": d.get("reason"), "time": e.time})
        elif e.type == "interface_proposed" and d.get("from_unit"):
            org["registry"]["proposals"].append({"unit_id": d.get("from_unit"), "interface": d.get("interface"),
                                                 "proposal": d.get("proposal"), "accept": None, "reason": None})
        elif e.type == "interface_decided" and d.get("from_unit"):
            p = next((p for p in reversed(org["registry"]["proposals"]) if p["accept"] is None
                      and p["interface"] == d.get("interface")), None)
            if p:
                p.update(accept=d.get("accept"), reason=d.get("reason"))
        elif e.type == "interface_notified":
            org["registry"]["notified"].append({k: d.get(k) for k in ("interface", "version", "units")})
        elif e.type == "unit_created":
            k = kid(d.get("unit_id"))
            k.update(title=d.get("title"), owns=d.get("owns") or [], attempts=d.get("attempt") or 1)
        elif e.type == "budget_carved":
            k = kid(d.get("unit_id"))
            k["carved_usd"] = round(k["carved_usd"] + (d.get("usd") or 0.0), 6)
        elif e.type == "budget_returned":
            k = kid(d.get("unit_id"))
            k["spent_usd"] = round(k["spent_usd"] + (d.get("spent") or 0.0), 6)
            k["returned_usd"] = round(k["returned_usd"] + (d.get("returned") or 0.0), 6)
        elif e.type == "renegotiation":
            org["renegotiations"].append({k: d.get(k) for k in ("unit_id", "action", "usd", "reason", "source")})
            if d.get("action") in ("extend", "move") and d.get("usd"):
                k = kid(d.get("unit_id"))
                k["carved_usd"] = round(k["carved_usd"] + d["usd"], 6)
        elif e.type == "commitment_sample":
            org["commitments"].setdefault(d.get("unit_id"), []).append(
                {k: d.get(k) for k in ("t_s", "done", "total", "progress", "spent_usd", "carved_usd", "spend", "drift")})
        elif e.type == "child_report":
            k = kid(d.get("unit_id"))
            k.update(status=d.get("status"), report=d.get("report"))
        elif e.type == "spot_check":
            org["spot_checks"].append({k: d.get(k) for k in ("unit_id", "passed", "claimed", "detail", "tests")})
            if not d.get("passed"):
                kid(d.get("unit_id"))["trust"] = "low"
        elif e.type == "integration_round" and d.get("fix_units") is not None:
            org["integration"].append({"round": d.get("round"), "fix_units": d.get("fix_units")})
    return org
