"""Stage 2, step 7: the load meter. A pure function of a run's events, so the report, the
index, `vsm show` and the UI (via the folded unit) all show the same numbers.

It measures how much the unit's management costs as delegation grows, to find where load
climbs (the question Stage 3 has to answer before units get children):

  manager        planner / replanner / decider calls: their context tokens and cost
  manager_calls  one row per manager call: its purpose, context tokens, and how many tasks the
                 plan had then (does the manager's context grow with the number of tasks?)
  workers        task-worker calls: tokens, cost, and summed call time
  decisions      tasks planned, interface proposals decided, replans, reworks, fix tasks;
                 and decisions per minute of the run
  interface      proposals, accepted, failures blamed on a bad interface
  packet         reads outside the packet, failures for missing context, self-reported extra reads
  parallel_gain  summed worker time / wall time of the delegate phase (> 1 = parallel helped)
  manager_ratio  manager cost / worker cost (the manager doing the work shows up here)
  series         one sample per decision (load_sample events), for a chart of where load climbs

The shape of this dict is the contract with the UI (Step 8): keys are only ever added.
"""

from __future__ import annotations

from datetime import datetime

RESTRUCTURING = {"diagnosis", "restructure"}
MANAGER = {"plan", "decide"} | RESTRUCTURING
WORKER = {"task"}
CHARTER_ETC = {"charter", "review", "work"}


def _t(e) -> datetime:
    return datetime.fromisoformat(e.time)


def _tok(d: dict | None) -> int:
    d = d or {}
    return int((d.get("input_tokens") or 0) + (d.get("output_tokens") or 0) + (d.get("cache_read_input_tokens") or 0)
               + (d.get("cache_creation_input_tokens") or 0))


def restructuring(events) -> dict:
    """Finished restructuring management calls, including diagnosis without an applied change."""
    bucket = {"calls": 0, "tokens": 0, "cost_usd": 0.0}
    started = set()
    for e in events:
        purpose = e.data.get("purpose")
        if e.type == "call_started" and purpose in RESTRUCTURING:
            started.add(e.call_id)
        elif e.type == "call_finished" and (purpose in RESTRUCTURING or e.call_id in started):
            bucket["calls"] += 1
            bucket["tokens"] += _tok(e.data.get("tokens"))
            bucket["cost_usd"] += e.data.get("cost_usd") or 0.0
    bucket["cost_usd"] = round(bucket["cost_usd"], 6)
    return bucket


def compute(events) -> dict | None:
    """None unless the run delegated or made a restructuring management call."""
    restructuring_load = restructuring(events)
    if not restructuring_load["calls"] and not any(e.type == "plan_accepted" for e in events):
        return None
    purpose = {}
    m = {"calls": 0, "tokens": 0, "context_tokens": 0, "cost_usd": 0.0}
    w = {"calls": 0, "tokens": 0, "cost_usd": 0.0, "time_s": 0.0}
    dec = {"tasks_planned": 0, "proposals_decided": 0, "replans": 0, "reworks": 0, "fix_tasks": 0}
    iface = {"proposals": 0, "accepted": 0, "bad_interface_failures": 0}
    packet = {"reads_outside": 0, "missing_context_failures": 0, "extra_reads_reported": 0}
    first_task = last_task = None
    calls, tasks_now = [], 0
    for e in events:
        d = e.data
        if e.type == "call_started":
            purpose[e.call_id] = d.get("purpose")
        elif e.type == "call_finished":
            p = purpose.get(e.call_id) or d.get("purpose")
            if p in MANAGER:
                m["calls"] += 1
                m["tokens"] += _tok(d.get("tokens"))
                tk = d.get("tokens") or {}  # the context = fresh input + cached input (most of it, live)
                ctx = int(sum(tk.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                      "cache_creation_input_tokens")))
                m["context_tokens"] += ctx
                m["cost_usd"] += d.get("cost_usd") or 0.0
                calls.append({"purpose": p, "context_tokens": ctx, "tasks": tasks_now,
                              "cost_usd": round(d.get("cost_usd") or 0.0, 6)})
            elif p in WORKER:
                w["calls"] += 1
                w["tokens"] += _tok(d.get("tokens"))
                w["cost_usd"] += d.get("cost_usd") or 0.0
                w["time_s"] += d.get("duration_s") or 0.0
        elif e.type == "plan_accepted":
            tasks_now = len(((d.get("taskgraph") or {}).get("graph") or {}).get("nodes") or [])
            if not d.get("replan"):
                dec["tasks_planned"] = tasks_now
        elif e.type == "replan":
            dec["replans"] += 1
        elif e.type == "interface_proposed":
            iface["proposals"] += 1
        elif e.type == "interface_decided":
            dec["proposals_decided"] += 1
            iface["accepted"] += bool(d.get("accept"))
        elif e.type == "task_rework":
            dec["reworks"] += 1
        elif e.type == "integration_round":
            dec["fix_tasks"] += len(d.get("fix_tasks") or [])
        elif e.type == "read_outside_packet":
            packet["reads_outside"] += 1
        elif e.type == "task_finished":
            cause = d.get("failure_cause")
            if d.get("status") != "done" and cause == "bad_interface":
                iface["bad_interface_failures"] += 1
            if d.get("status") != "done" and cause == "missing_context":
                packet["missing_context_failures"] += 1
            packet["extra_reads_reported"] += len(d.get("extra_reads") or [])
        if e.type.startswith("task_") or e.type in ("merge_done", "read_outside_packet"):
            first_task = first_task or _t(e)
            last_task = _t(e)
    total = sum(dec.values())
    run_s = (_t(events[-1]) - _t(events[0])).total_seconds() if len(events) > 1 else 0.0
    wall = (last_task - first_task).total_seconds() if first_task and last_task else 0.0
    m["cost_usd"], w["cost_usd"], w["time_s"] = round(m["cost_usd"], 6), round(w["cost_usd"], 6), round(w["time_s"], 2)
    return {
        "manager": m, "workers": w, "manager_calls": calls, "restructuring": restructuring_load,
        "decisions": {**dec, "total": total, "per_min": round(total / (run_s / 60), 2) if run_s > 0 else None},
        "interface": iface, "packet": packet,
        "wall_s": round(wall, 2), "run_s": round(run_s, 2),
        "parallel_gain": round(w["time_s"] / wall, 2) if wall > 0 else None,
        "manager_ratio": round(m["cost_usd"] / w["cost_usd"], 3) if w["cost_usd"] else None,
        "series": [{k: e.data.get(k) for k in ("t_s", "decisions", "manager_tokens", "worker_time_s", "running",
                                              "done", "trigger")}
                   for e in events if e.type == "load_sample"],
    }


def sample(events, trigger: str, running: int, done: int) -> dict:
    """The data of one load_sample event (logged after each decision)."""
    c = compute(events) or {}
    t0 = _t(events[0]) if events else None
    return {"trigger": trigger, "t_s": round((_t(events[-1]) - t0).total_seconds(), 2) if t0 else 0.0,
            "decisions": (c.get("decisions") or {}).get("total", 0),
            "manager_tokens": (c.get("manager") or {}).get("tokens", 0),
            "worker_time_s": (c.get("workers") or {}).get("time_s", 0.0), "running": running, "done": done}


MANAGEMENT = {"plan", "decide", "activities", "drivers", "contract", "registry", "renegotiate", "charter", "review"}
WORK = {"task", "work"}


def org_load(events, root_id: str, inputs: dict | None = None) -> dict:
    """Stage 3: load per unit (the root and each child) and the management-to-work token ratio,
    next to what the evaluator projected a single delegating manager's context would be."""
    purpose, unit_of = {}, {}
    units: dict[str, dict] = {}
    for e in events:
        uid = getattr(e, "unit_id", None) or root_id
        if e.type == "call_started":
            purpose[e.call_id] = e.data.get("purpose")
            unit_of[e.call_id] = uid
        elif e.type == "call_finished" and e.call_id in purpose:
            u = units.setdefault(unit_of[e.call_id], {"management_tokens": 0, "work_tokens": 0, "management_calls": 0,
                                                      "work_calls": 0, "max_context_tokens": 0, "cost_usd": 0.0})
            tk = e.data.get("tokens") or {}
            ctx = int(sum(tk.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                  "cache_creation_input_tokens")))
            p = purpose[e.call_id]
            if p in WORK:
                u["work_tokens"] += _tok(tk)
                u["work_calls"] += 1
            else:
                u["management_tokens"] += _tok(tk)
                u["management_calls"] += 1
                u["max_context_tokens"] = max(u["max_context_tokens"], ctx)
            u["cost_usd"] = round(u["cost_usd"] + (e.data.get("cost_usd") or 0.0), 6)
    mt = sum(u["management_tokens"] for u in units.values())
    wt = sum(u["work_tokens"] for u in units.values())
    for u in units.values():
        u["ratio"] = round(u["management_tokens"] / u["work_tokens"], 3) if u["work_tokens"] else None
    parents: dict[str, dict] = {}  # Stage 4: what each parent's own calls read (should stay flat)
    for e in events:
        if e.type == "parent_context":
            p = parents.setdefault(e.data.get("unit_id") or root_id, {"depth": e.data.get("depth"), "calls": 0,
                                                                      "max_prompt_tokens": 0, "children": 0})
            p["calls"] += 1
            p["max_prompt_tokens"] = max(p["max_prompt_tokens"], e.data.get("prompt_tokens") or 0)
            p["children"] = max(p["children"], e.data.get("children") or 0)
    root = units.get(root_id) or {}
    return {"units": units, "parents": parents, "management_tokens": mt, "work_tokens": wt,
            "restructuring": restructuring(events),
            "management_to_work": round(mt / wt, 3) if wt else None,
            "root_max_context_tokens": root.get("max_context_tokens", 0),
            "projected_delegate_context": (inputs or {}).get("projected_delegate_context"),
            "projected_delegate_decisions": (inputs or {}).get("projected_delegate_decisions")}
