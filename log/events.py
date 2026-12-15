"""Common event schema + append-only JSONL writer.

Every run has two files in var/logs/:
  <run_id>.<engine>.jsonl   the engine's raw lines, untouched (written by the adapter)
  <run_id>.events.jsonl     this schema: agent events (translated) + our own events
Nothing downstream needs to know which engine produced an agent event.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

from pydantic import BaseModel, Field

from adapters.base import AgentEvent

# Events the kernel itself emits (src="ours").
OUR_EVENTS = {
    "run_started", "sandbox_created", "limits_set", "followup_sent", "config_file_written",
    "run_finished", "tests_checked", "usage_limited", "auth_error", "infra_error",
    # additions (docs/stage0_plan.md): freeze summary, cleanup, and the end-of-run marker
    "freeze_done", "sandbox_deleted", "run_closed",
    # Stage 1: one trustworthy unit (docs/stage1_plan.md, "Event contract")
    "unit_started", "call_started", "call_finished", "charter_set", "invented_scope", "charter_repair",
    "uncovered_goal",
    "needs_human", "human_answer", "run_resumed", "worker_result", "check_result",
    "review_findings", "audit_verdict", "rework_sent", "gap_planted", "guard_blocked",
    "report_mismatch", "unit_report", "unit_finished",
    # Stage 2: delegation without autonomy (docs/stage2_plan.md)
    "work_mode_chosen", "plan_proposed", "plan_accepted", "replan", "task_started", "task_finished", "task_check",
    "task_rework", "task_blocked", "task_waiting", "read_outside_packet", "merge_done", "merge_conflict",
    "interface_proposed", "interface_decided", "integration_round", "load_sample", "task_status", "task_requeued",
    # Stage 3: one level of unfolding (docs/stage3_plan.md). Names fixed in step 1: the UI builds on them.
    "unit_created", "unit_status", "budget_carved", "budget_returned", "orggraph_version",
    "activities_proposed", "activities_accepted", "drivers_set", "unfold_decision", "registry_version",
    "interface_notified", "commitment_sample", "renegotiation", "child_report", "spot_check",
    # Stage 3 audit fixes: the parent's choice after a failed child, a child's overshoot, the parent's own fixes
    "child_decision", "over_carve", "parent_fix",
    # Stage 4: recursion with VSM regulation (docs/stage4_plan.md). Names fixed in step 1: the UI builds on them.
    "cancel_propagated", "parent_context", "alarm_raised", "alarm_routed", "alarm_resolved",
    "s4_triggered", "s4_proposal", "s5_decision", "functions_table",
    "requirement_received", "function_routed", "budget_moved", "s4_action_failed",
    # Stage 5: restructuring during the run (docs/stage5_plan.md). Names fixed in step 1: the UI builds on them.
    "health_signal", "diagnosis", "restructure_proposed", "restructure_checked", "restructure_applied",
    "restructure_rolled_back", "unit_paused", "unit_resumed",
    # One mode (docs/one_mode_plan.md): the unit's own choice of tool (S3) and the kernel's check (S5)
    "unit_choice", "unit_choice_checked",
    # One mode (docs/one_mode_plan.md, 62fd9a8d fixes): a fix task/child the fix round had no budget for
    "fix_skipped",
    # One mode, divide mid-work (kernel/midwork.py): a hand_out unit's task became a child unit
    "task_promoted",
}
# The VSM system each kernel event belongs to. The UI's twin is ui/web/src/lib/stag.ts ("algedonic" there is
# "alarm"); tests/test_stag_mapping.py keeps the two equal.
VSM_OF = {
    "charter_set": "S5", "invented_scope": "S5", "needs_human": "S5", "human_answer": "S5",
    "charter_repair": "S5", "uncovered_goal": "S5",
    "unit_report": "S5", "worker_result": "S1", "guard_blocked": "S3", "check_result": "S3*",
    "review_findings": "S3*", "audit_verdict": "S3*", "rework_sent": "S4",
    "work_mode_chosen": "S3", "plan_proposed": "S2", "plan_accepted": "S2", "replan": "S4",
    "task_started": "S1", "task_finished": "S1", "task_check": "S3*", "task_rework": "S1", "task_blocked": "S1",
    "task_waiting": "S3", "read_outside_packet": "S3", "merge_done": "S2", "merge_conflict": "S2",
    "interface_proposed": "S2", "interface_decided": "S2", "integration_round": "S4", "load_sample": "S3",
    "task_status": "S1",
    "report_mismatch": "S3*",
    "task_requeued": "S2",
    "unit_created": "S1", "unit_status": "S3", "budget_carved": "S3", "budget_returned": "S3",
    "orggraph_version": "S3", "activities_proposed": "S4", "activities_accepted": "S4", "drivers_set": "S4",
    "unfold_decision": "S3", "registry_version": "S2", "interface_notified": "S2", "commitment_sample": "S3",
    "renegotiation": "S3", "child_report": "S1", "spot_check": "S3*",
    "child_decision": "S3", "over_carve": "S3", "parent_fix": "S1",
    "cancel_propagated": "S3", "parent_context": "S3", "alarm_raised": "algedonic", "alarm_routed": "algedonic",
    "alarm_resolved": "algedonic", "s4_triggered": "S4", "s4_proposal": "S4", "s5_decision": "S5",
    "functions_table": "S5", "requirement_received": "S4", "function_routed": "S5",
    "budget_moved": "S3", "s4_action_failed": "S5",
    "health_signal": "S3", "diagnosis": "S4", "restructure_proposed": "S4", "restructure_checked": "S5",
    "restructure_applied": "S3", "restructure_rolled_back": "S3", "unit_paused": "S3", "unit_resumed": "S3",
    "unit_choice": "S3", "unit_choice_checked": "S5",
    # kept equal to ui/web/src/lib/stag.ts by tests/test_stag_mapping.py
    "fix_skipped": "S3",
    "task_promoted": "S3",
}
PURPOSE_VSM = {"charter": "S5", "work": "S1", "review": "S3*", "plan": "S2", "task": "S1", "decide": "S2",
               "activities": "S4", "drivers": "S4", "contract": "S2", "registry": "S2", "renegotiate": "S3",
               "s4": "S4", "s5": "S5", "alarm": "algedonic", "choose": "S3"}
# Agent event types produced by the adapters' translators.
AGENT_EVENTS = {"session_started", "message", "thinking", "tool_call", "tool_result",
                "permission_denied", "limit_info", "final", "notice", "other"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Event(BaseModel):
    seq: int
    run_id: str
    engine: str
    src: Literal["agent", "ours"]
    type: str
    time: str
    unit_id: str | None = None  # Stage 1+: the operational unit this event belongs to
    parent_unit_id: str | None = None  # Stage 1+: recursion parent (None until Stage 3)
    call_id: str | None = None  # Stage 1+: the engine call (session) this event came from
    # Stage 1 calls: the model's turn inside the call (1, 2, ...; 0 for kernel events).
    # Stage 0 runs (no call_id): 0 = first invocation, 1 = the follow-up.
    turn: int = 0
    task_id: str | None = None  # Stage 2+: the delegated task this event belongs to
    worker: str | None = None  # Stage 2+: the worker lane (W1, W2, ...) that ran it
    summary: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class EventLog:
    """Appends events for one run. Flushes every line so `vsm show --follow` works
    from another terminal while the run is in progress.

    Stage 2: several calls run at once. There is still ONE writer: every line goes through
    one lock (sequence number, file append and listeners together), so lines never interleave
    and seq stays gap-free. Each call writes through its own CallLog view, which carries the
    call id, task and worker and counts that call's turns; nothing about a call is global."""

    def __init__(self, path: Path, run_id: str, engine: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id, self.engine = run_id, engine
        self.unit_id: str | None = None
        self.listeners: list[Callable[[Event], None]] = []
        self._lock = threading.RLock()
        self._seq = sum(1 for _ in open(self.path, encoding="utf-8")) if self.path.exists() else 0

    def _write(self, src: str, type_: str, summary: str, data: dict, *, turn: int = 0,
               call_id: str | None = None, task_id: str | None = None, worker: str | None = None,
               unit_id: str | None = None, parent_unit_id: str | None = None) -> Event:
        with self._lock:
            ev = Event(seq=self._seq, run_id=self.run_id, engine=self.engine, src=src, type=type_,
                       time=now_iso(), turn=turn, summary=summary, data=data, unit_id=unit_id or self.unit_id,
                       parent_unit_id=parent_unit_id, call_id=call_id, task_id=task_id, worker=worker)
            self._seq += 1
            with open(self.path, "a", encoding="utf-8", newline="\n") as f:
                f.write(ev.model_dump_json() + "\n")
            for cb in list(self.listeners):
                cb(ev)
            return ev

    def ours(self, type_: str, summary: str = "", /, *, _task_id: str | None = None, _worker: str | None = None,
             **data: Any) -> Event:
        assert type_ in OUR_EVENTS, type_
        return self._write("ours", type_, summary, data, task_id=_task_id, worker=_worker)

    def agent(self, ev: AgentEvent) -> Event:
        """An agent event outside any call (e.g. an engine cleanup notice)."""
        data = dict(ev.data)
        if ev.time:
            data["engine_time"] = ev.time
        return self._write("agent", ev.type, ev.summary, data)

    def for_call(self, call_id: str, task_id: str | None = None, worker: str | None = None) -> "CallLog":
        return CallLog(self, call_id, task_id, worker)

    def for_unit(self, unit_id: str, parent_unit_id: str | None) -> "UnitLog":
        """Stage 3: a child unit writes to the same run log (one writer), stamped with its own unit."""
        return UnitLog(self, unit_id, parent_unit_id)


class UnitLog(EventLog):
    """One unit's view of the run log. Same file, same lock, same sequence; every line carries
    this unit's id and its parent's."""

    def __init__(self, root: EventLog, unit_id: str, parent_unit_id: str | None):
        self.root, self.unit_id, self.parent_unit_id = root, unit_id, parent_unit_id
        self.path, self.run_id, self.engine, self.listeners = root.path, root.run_id, root.engine, root.listeners

    def _write(self, src, type_, summary, data, **kw) -> Event:
        return self.root._write(src, type_, summary, data, unit_id=self.unit_id, parent_unit_id=self.parent_unit_id,
                                **kw)


class CallLog:
    """One call's view of the run log: stamps call_id / task_id / worker, counts the call's own
    turns, and keeps the call's events (what the guard inspects afterwards)."""

    def __init__(self, log: EventLog, call_id: str, task_id: str | None, worker: str | None):
        self.log, self.call_id, self.task_id, self.worker = log, call_id, task_id, worker
        self.turn = 0
        self._in_response = False
        self.events: list[Event] = []

    def _w(self, src, type_, summary, data, turn) -> Event:
        ev = self.log._write(src, type_, summary, data, turn=turn, call_id=self.call_id, task_id=self.task_id,
                             worker=self.worker)
        self.events.append(ev)
        return ev

    def ours(self, type_: str, summary: str = "", /, **data: Any) -> Event:
        assert type_ in OUR_EVENTS, type_
        return self._w("ours", type_, summary, data, 0)  # kernel events have turn 0, even inside a call

    def agent(self, ev: AgentEvent) -> Event:
        # A real turn number: a new turn starts when the model begins a response
        # (message/thinking/tool_call) after anything else (start, tool results).
        responding = ev.type in ("message", "thinking", "tool_call")
        if responding and not self._in_response:
            self.turn += 1
        self._in_response = responding
        data = dict(ev.data)
        if ev.time:
            data["engine_time"] = ev.time
        return self._w("agent", ev.type, ev.summary, data, self.turn)


def _parse_line(line: str) -> Event | None:
    """One events line, or None if it can't be parsed (a crash mid-write leaves a torn line;
    one bad line must never stop a replay or a live view)."""
    try:
        return Event.model_validate_json(line)
    except ValueError:
        return None


def read_events(path: Path) -> list[Event]:
    if not Path(path).exists():
        return []
    with open(path, "rb") as f:
        data = f.read()
    # The writer may be half-way through the last line right now: a torn line just doesn't parse.
    out = []
    for raw in data.split(b"\n"):
        if raw.strip():
            ev = _parse_line(raw.decode("utf-8", errors="replace"))
            if ev is not None:
                out.append(ev)
    return out


class Tail:
    """Incremental reader for an events file: each read_new() returns only the complete
    lines appended since the last call. Shared by `vsm show --follow` and the UI's SSE.
    It buffers BYTES and decodes whole lines only: a read can end in the middle of a
    multi-byte character (·, →, …), which used to crash the live view."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.pos = 0
        self.buf = b""

    def read_new(self) -> list[Event]:
        if not self.path.exists():
            return []
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            chunk = f.read()
            self.pos = f.tell()
        if not chunk:
            return []
        self.buf += chunk
        *complete, self.buf = self.buf.split(b"\n")
        out = []
        for raw in complete:
            if raw.strip():
                ev = _parse_line(raw.decode("utf-8", errors="replace"))
                if ev is not None:
                    out.append(ev)
        return out


def follow_events(path: Path, stop_type: str = "run_closed", poll_s: float = 0.4,
                  idle_timeout_s: float | None = None) -> Iterator[Event]:
    """Tail an events file (like `tail -f`), yielding complete lines until `stop_type`."""
    tail = Tail(path)
    last_activity = time.monotonic()
    while True:
        new = tail.read_new()
        if new:
            last_activity = time.monotonic()
        for ev in new:
            yield ev
            if ev.type == stop_type:
                return
        if idle_timeout_s is not None and time.monotonic() - last_activity > idle_timeout_s:
            return
        time.sleep(poll_s)


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
