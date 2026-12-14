"""Read unit health from kernel events. No model calls or operational changes."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from kernel import config
from kernel.tree import tree_of
from log.events import Event, Tail

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

DECISIONS = {"work_mode_chosen", "unfold_decision", "child_decision", "interface_decided", "replan",
             "renegotiation", "plan_accepted", "s5_decision"}
OBSERVATIONS = DECISIONS | {"alarm_raised", "audit_verdict", "call_finished", "check_result", "commitment_sample",
                            "health_signal", "interface_notified", "interface_proposed", "load_sample",
                            "report_mismatch", "spot_check", "task_check", "task_finished", "task_started",
                            "task_status", "unit_finished", "unit_started", "worker_result"}


def subject(event: Event) -> str | None:
    # A parent's commitment samples and spot checks name the child in their payload.
    return event.data.get("unit_id") or event.unit_id


def _timestamp(event: Event) -> float:
    return datetime.fromisoformat(event.time).timestamp()


def _now() -> float:
    return datetime.now(timezone.utc).timestamp()


def _state(tree) -> dict:
    if "health" not in tree.extra:
        tree.extra["health"] = {"config": config.load_engines()["health"], "tail": Tail(tree.log.path),
                                "events": [], "polled": {}, "emitted": {}}
    return tree.extra["health"]


def signal_key(data: dict) -> tuple:
    return data["unit_id"], data["signal"], tuple(data.get("pair") or ())


def _messages(events: list[Event]) -> dict[tuple[str, str], list[Event]]:
    pairs = defaultdict(list)
    for event in events:
        data = event.data
        if event.type == "interface_proposed":
            sender, receivers = data.get("from_unit"), [data.get("to_unit") or event.unit_id]
        elif event.type == "interface_notified":
            sender, receivers = data.get("from_unit"), data.get("pushed") or []
        else:
            continue
        for receiver in set(receivers):
            if sender and receiver and sender != receiver:
                pairs[tuple(sorted((sender, receiver)))].append(event)
    return pairs


def _audit_failures(events: list[Event]) -> list[Event]:
    failures = []
    checks = {}
    for event in events:
        if event.type == "unit_started":
            failures.extend(checks.values())
            checks.clear()
        elif event.type == "check_result" and event.data.get("passed") is False:
            # Several failed checks in one audit round count as one failure.
            checks[event.data.get("round", event.seq)] = event
        elif event.type in {"audit_verdict", "task_check", "spot_check"}:
            if event.type == "audit_verdict":
                checks.pop(event.data.get("round"), None)
            if event.data.get("passed") is False:
                failures.append(event)
    return sorted([*failures, *checks.values()], key=lambda event: event.seq)


def _budget_gap(events: list[Event], start: float, cfg: dict) -> tuple[float, list[Event]]:
    attempt = next((i for i in range(len(events) - 1, -1, -1) if events[i].type == "unit_started"), 0)
    events = events[attempt:]
    sample = next((e for e in reversed(events) if e.type == "commitment_sample"), None)
    plan = next((e for e in reversed(events) if e.type == "plan_accepted"), None)
    if sample is not None and _timestamp(sample) >= start and sample.data.get("total"):
        spend = sample.data["spend"]
        progress = sample.data["done"] / sample.data["total"]
        return spend - progress, [sample] if spend >= cfg["min_spend_share"] else []
    if plan is None:
        return 0.0, []
    nodes = (plan.data.get("taskgraph", {}).get("graph", {}).get("nodes") or [])
    if not nodes:
        return 0.0, []
    statuses = {n["id"]: n.get("status") for n in nodes}
    latest = {e.task_id: e for e in events if e.seq > plan.seq and e.type == "task_status" and e.task_id in statuses}
    statuses.update({tid: e.data.get("status") for tid, e in latest.items()})
    calls = [e for e in events if e.type == "call_finished"]
    budget = events[0].data.get("budget") or {}
    limit = budget.get("budget_usd") or budget.get("usd")
    if not limit or not calls:
        return 0.0, []
    spend = sum(e.data.get("cost_usd") or 0 for e in calls) / limit
    evidence = [plan, calls[-1], *latest.values()]
    fresh = _timestamp(max(evidence, key=lambda e: e.seq)) >= start
    return spend - sum(s == "done" for s in statuses.values()) / len(statuses), (
        evidence if spend >= cfg["min_spend_share"] and fresh else [])


def _quiet_decisions(events: list[Event], recent_work: list[Event], decisions: list[Event],
                     start: float, managing: bool) -> tuple[int, list[Event]]:
    began = next((e for e in reversed(events) if e.type == "unit_started"), None)
    if began is None or _timestamp(began) > start:
        return 0, []
    attempt = [e for e in events if e.seq > began.seq]
    if any(e.type == "unit_finished" for e in attempt):
        return 0, []
    if not managing:
        plan = next((e for e in reversed(attempt) if e.type == "plan_accepted"), None)
        graph = ((plan.data.get("taskgraph") or {}).get("graph") or {}) if plan else {}
        if not graph.get("nodes"):
            return 0, []
    work = [e for e in recent_work if e.seq > began.seq and (
        e.type == "task_started" or (e.type in {"task_finished", "worker_result"} and e.data.get("status") == "done"))]
    if not work:
        return 0, []
    samples = [e for e in attempt if e.type == "load_sample"]
    before = next((e for e in reversed(samples) if _timestamp(e) < start), None)
    baseline = before.data["decisions"] if before else 0
    sample_count = samples[-1].data["decisions"] - baseline if samples else 0
    return max(sample_count, len(decisions)), [began, *samples[-1:], max(work, key=lambda e: e.seq), *decisions]


def _escalation(event: Event) -> bool:
    return event.type == "alarm_raised" or (
        event.type in {"task_finished", "worker_result"} and event.data.get("status") == "need_help")


def check(ctx: Ctx) -> list[dict]:
    """Check this unit and its direct children on the poll cadence, once per signal per window."""
    tree = tree_of(ctx)
    with tree._lock:
        state = _state(tree)
        cfg = state["config"]
        now = _now()
        if now - state["polled"].get(ctx.unit_id, float("-inf")) < cfg["cadence_s"]:
            return []
        state["polled"][ctx.unit_id] = now
        span = cfg["window_s"]
        start = now - span
        quiet_span = 2 * span
        quiet_start = now - quiet_span
        new = [e for e in state["tail"].read_new() if e.src == "ours" and e.type in OBSERVATIONS]
        state["events"].extend(new)
        for event in new:
            if event.type == "health_signal":
                key = signal_key(event.data)
                state["emitted"][key] = max(event.data["window"]["end"], state["emitted"].get(key, 0))
        subjects = {ctx.unit_id, *(uid for uid, u in tree.units.items() if u["parent"] == ctx.unit_id)}
        children_by_unit = defaultdict(list)
        units = tree.og.units.copy() if tree.og is not None else tree.units
        for uid, unit in units.items():
            children_by_unit[unit["parent"]].append(uid)
        by_unit = defaultdict(list)
        recent_by_unit = defaultdict(list)
        decisions_by_unit = defaultdict(list)
        all_recent = []
        for event in state["events"]:
            uid = subject(event)
            if uid in subjects:
                by_unit[uid].append(event)
            timestamp = _timestamp(event)
            if timestamp >= start:
                all_recent.append(event)
                recent_by_unit[uid].append(event)
            if timestamp >= quiet_start and event.type in DECISIONS:
                actor = event.data.get("by") if event.type == "s5_decision" else event.unit_id
                decisions_by_unit[actor].append(event)
        pairs = _messages(all_recent)
        signals = []
        for uid in sorted(subjects):
            events, recent = by_unit[uid], recent_by_unit[uid]

            def emit(signal, value, threshold, evidence, *, pair=None, low=False, seconds=span):
                data = {"unit_id": uid, "signal": signal, "value": round(value, 4), "threshold": threshold,
                        "window": {"start": now - seconds, "end": now, "seconds": seconds},
                        "evidence": sorted({event.seq for event in evidence})}
                if pair:
                    data["pair"] = list(pair)
                key = signal_key(data)
                crossed = value <= threshold if low else value >= threshold
                if evidence and crossed and now - state["emitted"].get(key, float("-inf")) >= seconds:
                    log = tree.log.for_unit(uid, tree.units[uid]["parent"])
                    log.ours("health_signal", f"{uid}: {signal} ({value:.3g})", **data)
                    state["emitted"][key] = now
                    signals.append(data)

            raised = [e for e in recent if _escalation(e)]
            previous = [e for e in events if start - span <= _timestamp(e) < start and _escalation(e)]
            emit("escalation_rising", len(raised) - len(previous), cfg["escalation_increase"], raised + previous)
            gap, evidence = _budget_gap(events, start, cfg)
            emit("budget_ahead_of_progress", gap, cfg["budget_progress_gap"], evidence)
            failed = _audit_failures(recent)
            emit("repeated_audit_failures", len(failed), cfg["audit_failures"], failed)
            for pair, messages in pairs.items():
                if uid in pair:
                    emit("heavy_messaging", len(messages), cfg["pair_messages"], messages, pair=pair)
            children = children_by_unit[uid]
            managing = bool(children or getattr(tree.live.get(uid), "delegation", None))
            recent_work = recent + [e for child in children for e in recent_by_unit[child]]
            # The root has no parent to fold into, and a top-level manager whose children work without
            # needing it is the healthy case: only a middle manager can have "nothing to decide".
            if uid != tree.root_id:
                count, evidence = _quiet_decisions(events, recent_work, decisions_by_unit[uid], quiet_start,
                                                   managing)
                emit("few_decisions", count, cfg["max_quiet_decisions"], evidence, low=True, seconds=quiet_span)
            mismatches = [e for e in recent if e.type == "report_mismatch" and e.data.get("claimed", "done") == "done"]
            emit("report_mismatch", len(mismatches), cfg["report_mismatches"], mismatches)
        return signals
