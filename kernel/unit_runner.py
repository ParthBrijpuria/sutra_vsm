"""Stage 1: run one trustworthy unit.

    charter (S5) -> [needs_human: pause] -> work (S1) -> audit (S3*) -> rework (S4, at most N)
    -> report (to the parent, later) -> freeze -> hidden acceptance tests (our outside measure)

Limits are enforced here in code (S3): the ledger refuses calls when money/turns/time are
spent, and the guard fails the unit if anything outside the run folder changed. Like
kernel/runner.py, this module never builds an agent command or starts a process itself.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import threading
import traceback
import uuid
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pydantic import ValidationError

from adapters.base import AgentEvent, RunResult, RunSpec, Status
from kernel import alarms, audit, charter as charter_mod, checkpoint, config, delegate, mode as mode_mod, report as report_mod, s4, versions
from kernel.gate import UsageGate
from kernel.guard import Guard
from kernel.ledger import Ledger
from kernel.midwork import DIVIDE_SCHEMA
from kernel.runner import _config_guard, make_engine
from kernel.tasks import GOAL_TASK_ID, Task, goal_task, load_task, load_task_dir
from kernel.tree import CancelScope, tree_of
from kernel.unit import Call, UnitStatus
from log import store
from log.events import Event, EventLog, read_events
from sandbox.manager import Limits, LocalSandbox, snapshot_files

WORKER_SCHEMA = {
    "title": "worker_result",
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "failed", "need_help", "need_change", "need_divide"]},
        "summary": {"type": "string", "description": "2-3 lines: what you did and how you checked it"},
        "claims": {"type": "array", "items": {"type": "string"}, "description": "things you claim to have done"},
        "alarm": alarms.SCHEMA,
        "question": {"type": "string", "description": "only with status need_help: the one decision you need "
                                                      "from the user, as a clear question"},
        "proposal": {"type": "object", "description": "only with status need_change (a sub-unit): the shared "
                                                      "interface you need changed",
                     "properties": {"interface": {"type": "string"}, "change": {"type": "string"},
                                    "why": {"type": "string"}}},
        "divide": DIVIDE_SCHEMA,
    },
    "required": ["status", "summary", "claims"],
}
# Engine statuses that end the unit at once (not the worker's fault, or a hard limit).
STOP_ON = {Status.over_budget: UnitStatus.over_budget, Status.timed_out: UnitStatus.timed_out,
           Status.usage_limited: UnitStatus.usage_limited, Status.auth_error: UnitStatus.auth_error,
           Status.infra_error: UnitStatus.infra_error}


@dataclass
class Outcome:
    run_id: str
    status: UnitStatus
    tests: dict | None
    detail: str | None


class UnitStop(Exception):
    def __init__(self, status: UnitStatus, reason: str):
        super().__init__(reason)
        self.status, self.reason = status, reason


class NeedsHuman(Exception):
    """Algedonic signal: stop and ask the human. `paused` is set when the worker (not the
    charter) asked, so the unit can continue the same work session after the answer."""

    def __init__(self, questions: list[dict], paused: dict | None = None):
        super().__init__("needs a human")
        self.questions = questions
        self.paused = paused


@dataclass
class Ctx:
    task: Task
    run_id: str
    unit_id: str
    log: EventLog
    sandbox: LocalSandbox
    ledger: Ledger
    guard: Guard
    run_dir: Path
    options: dict
    calls: list[Call] = field(default_factory=list)
    engines: dict = field(default_factory=dict)
    clarifications: list[str] = field(default_factory=list)
    paused: dict | None = None  # {"round", "call_id"} while a worker waits for a human answer
    delegation: object = None  # Stage 2: the Delegation of a delegate-mode run
    # Stage 3-4: units nest. A child has its depth, its slice (owns), may_unfold (depth < the
    # tree's max_depth, kernel-enforced), and shares the run's tree, usage gate and slots.
    depth: int = 0
    parent_unit_id: str | None = None
    owns: list[str] | None = None  # a child's paths: its workers' Edit rules never go beyond them
    may_unfold: bool = True
    slots: object = None  # threading.Semaphore: one cap on workers across all units of the run
    cancel: CancelScope = field(default_factory=CancelScope)
    escalate: Callable | None = None  # a child's interface proposal goes up to the parent
    org: object = None  # Stage 3: the Unfolding of an unfold-mode run
    tree: object = None  # Stage 4: the run's RunTree (kernel/tree.py), shared by every unit
    # Stage 3 (audit B1): a child's lone worker runs in `ws`, a copy; the kernel copies its changes
    # back into the child's work folder, which an EscapeWatch (`box_watch`) holds to a manifest.
    # Any other write into the work folder (a sibling's code, say) is caught at the next check.
    box_watch: object = None
    ws: Path | None = None
    notes: list = field(default_factory=list)  # the parent's notes for the next work/task call (S2)
    checkpoint: dict = field(default_factory=dict)  # root work saved for a run-wide human pause
    charter: charter_mod.Charter | None = None

    gate: UsageGate = field(default_factory=UsageGate)
    plan_prefetch: object = None  # Stage 5 speed: the planner's call, started while the activity model runs
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    # -- Stage 3: a child's boxed work folder ----------------------------------------------
    def check_box(self, where: str) -> None:
        """The child's work folder must match the kernel's manifest (B1)."""
        problems = self.box_watch.problems() if self.box_watch is not None else []
        if problems:
            self.log.ours("guard_blocked", f"escape ({self.unit_id}, {where}): {problems[0]}"[:120], kind="escape",
                          reason=f"{self.unit_id}'s work folder changed outside the kernel's copy-back ({where})",
                          problems=problems)
            alarms.signal(self, "unsafe_action", problems[0], action="blocked")
            raise UnitStop(UnitStatus.guard_blocked, f"its work folder changed outside the kernel ({where}): "
                                                     f"{problems[0]}"[:300])

    def _ws_sync(self) -> Path:
        """Make the worker's copy equal to the work folder (keeps its path: resumed sessions)."""
        from kernel.s2 import apply
        work_now = snapshot_files(self.sandbox.work)
        ws_now = snapshot_files(self.ws) if self.ws.exists() else {}
        self.ws.mkdir(parents=True, exist_ok=True)
        apply(self.ws, {p: work_now.get(p) for p in set(work_now) | set(ws_now) if work_now.get(p) != ws_now.get(p)})
        return self.ws

    def _ws_copy_back(self, before: dict, after: dict) -> None:
        from kernel.s2 import apply
        from sandbox.manager import CONFIG_NAMES
        from pathlib import PurePosixPath
        changes = {p: after.get(p) for p in set(before) | set(after) if before.get(p) != after.get(p)
                   and not any(part in CONFIG_NAMES for part in PurePosixPath(p).parts)}
        if not changes:
            return
        with self.box_watch.lock:
            self.check_box("before the copy-back")
            apply(self.sandbox.work, changes)
            self.box_watch.merged(changes)

    def _parent_context(self, purpose: str, prompt: str, tokens: dict | None) -> None:
        """Stage 4 variety control: what a parent's own calls read, per call. It must stay flat as
        the subtree grows (a parent reads its children's reports and spot checks, never more)."""
        tk = tokens or {}
        tin = int(sum(tk.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                               "cache_creation_input_tokens")))
        kids = len(getattr(self.org, "specs", None) or (getattr(self.org.decision, "best", None) or {}).get(
            "children") or [])
        self.log.ours("parent_context", f"{self.unit_id} · {purpose} · ~{len(prompt) // 4} prompt tokens · "
                                        f"{kids} children", unit_id=self.unit_id, depth=self.depth, children=kids,
                      purpose=purpose, prompt_tokens=len(prompt) // 4, tokens_in=tin)

    def _engine(self, name: str):
        with self._lock:
            if name not in self.engines:
                self.engines[name] = make_engine(name)
            return self.engines[name]

    # -- one engine call, with S3 limits around it ------------------------------------------
    def _check_call_allowed(self) -> None:
        if self.cancel.is_set():
            raise UnitStop(UnitStatus.cancelled, "cancelled: the unit or its parent stopped")
        alarms.check_pause(self)

    def call(self, purpose: str, role: str, prompt: str, *, schema: dict | None, workdir: Path,
             round_: int = 0, resume: Call | None = None, tools: list[str] | None = None,
             reserve_usd: float | None = None, reserve_turns: int | None = None,
             task_id: str | None = None, worker: str | None = None,
             capture: list | None = None) -> tuple[Call, RunResult]:
        """Safe to call from several threads at once (Stage 2 workers). `reserve_*` is this call's
        share of the unit budget (None = all that's left, as for a lone Stage 1 call); `tools`
        replaces the role's allow-list (a task worker's per-file Edit rules); `capture` receives
        the call's own events."""
        checkpoint.wait_for_call(self)
        tag = {"_task_id": task_id, "_worker": worker}
        if not self.gate.is_open():
            self.log.ours("guard_blocked", f"usage: refused the {purpose} call · usage limit hit earlier",
                          kind="usage", reason=self.gate.reason, refused=purpose, **tag)
            raise UnitStop(UnitStatus.usage_limited, self.gate.reason or "usage limit")
        call_id = str(uuid.uuid4())
        if reserve_turns is None:  # a lone call can't use more turns than its own cap: hold only that, so a
            # parent call in flight doesn't block its siblings' calls and carves (the "N held by running calls"
            # flake in the unfold retry tests: one decide call held all 60 free turns)
            over = self.options if purpose in ("work", "task") else {}
            cap = config.role_config(role, engine=over.get("engine"), model=over.get("model")).max_turns \
                or self.task.limits.max_turns
            free = self.ledger.left_turns()
            if cap and free is not None and cap < free:
                reserve_turns = cap
        held, refused = self.ledger.reserve(call_id, reserve_usd, reserve_turns)
        if refused:
            kind, reason = refused
            self.log.ours("guard_blocked", f"{kind}: refused the {purpose} call · {reason}", kind=kind,
                          reason=reason, refused=purpose, **tag)
            alarms.signal(self, "budget_exhausted", reason, action="call refused")
            raise UnitStop(UnitStatus.timed_out if kind == "time" else UnitStatus.over_budget, reason)

        try:
            over = self.options if purpose in ("work", "task") else {}
            rc = config.role_config(role, engine=over.get("engine"), model=over.get("model"))
            eng = self._engine(rc.engine)
            limits = self.task.limits
            usd_left, turns_left, secs_left = held["usd"], held["turns"], self.ledger.left_s()
            max_turns = rc.max_turns or limits.max_turns
            if turns_left is not None:
                max_turns = min(max_turns or turns_left, turns_left)
            timeout = int(min(limits.timeout_s, secs_left)) if secs_left is not None else limits.timeout_s
            call = Call(call_id=call_id, purpose=purpose, round=round_, role=rc.role, engine=rc.engine,
                        model=rc.model, resumes=resume.call_id if resume else None)
            spec = RunSpec(run_id=self.run_id, call_id=call.call_id, engine=rc.engine, prompt=prompt,
                           role_prompt=config.role_prompt(rc.role), model=rc.model, workdir=str(workdir),
                           tools=tools if tools is not None else rc.tools, max_budget_usd=usd_left,
                           max_turns=max_turns, timeout_s=timeout, json_schema=schema,
                           resume_session=resume.session_id if resume else None,
                           deny_read=config.protected_paths())
            call.raw_log = str(eng.log_path(self.run_id, call.call_id))  # each call has its own raw log
        except Exception:
            self.ledger.release(call_id)
            raise

        clog = self.log.for_call(call.call_id, task_id, worker)
        slots = self.slots if self.slots is not None and purpose in ("work", "task") else nullcontext()
        tree = tree_of(self)
        guarded = False
        with ExitStack() as in_flight:
            try:
                while True:
                    checkpoint.wait_for_call(self)
                    with slots:
                        with tree._lock:
                            if not checkpoint.admit_call(self):
                                continue
                            in_flight.callback(checkpoint.call_done, self)
                        if self.notes and purpose in ("work", "task"):
                            with self._lock:
                                pending, self.notes = self.notes, []
                            prompt += "\n\nNOTE FROM THE PARENT UNIT (sent while you worked):\n" + "\n".join(
                                f"- {n}" for n in pending)
                            spec.prompt = prompt
                        boxed = self.box_watch is not None and purpose == "work"
                        if boxed:
                            self.check_box(f"before the {purpose} call")
                            workdir = self._ws_sync()
                            spec.workdir = str(workdir)
                            ws_before = snapshot_files(workdir)
                        if self.owns is not None and purpose == "work" and tools is None:  # a child's lone worker: its slice
                            from kernel.s2 import edit_rules
                            spec.tools = [t for t in (rc.tools or []) if t not in ("Edit", "Write")] + edit_rules(self.owns)
                        permission = eng.permission_summary(spec)
                        self.guard.before_call(call.call_id, " · ".join(x for x in (worker, task_id) if x) or purpose)
                        guarded = True
                        with tree._lock:
                            self._check_call_allowed()
                        clog.ours("call_started", f"{purpose}{f' · round {round_}' if round_ else ''} · {rc.engine} "
                                                  f"{rc.model or 'default'}", purpose=purpose, round=round_, role=rc.role,
                                  engine=rc.engine, model=rc.model, resumes=call.resumes, raw_log=call.raw_log,
                                  budget_left_usd=usd_left, turns_left=turns_left, timeout_s=timeout,
                                  permission=permission)
                        result = eng.run(spec, self.sandbox.executor(), on_event=clog.agent)
                    break
            except BaseException:
                self.ledger.release(call.call_id)
                if guarded:
                    self.guard.after_call([], workdir, call.call_id)
                raise
            if boxed and not self.cancel.is_set():  # copy its changes back, so the parent's pushes survive
                self._ws_copy_back(ws_before, snapshot_files(workdir))
            call.status, call.session_id, call.model = result.status.value, result.session_id, result.model or rc.model
            call.cost_usd, call.tokens, call.turns, call.duration_s = (result.cost_usd, result.tokens, result.turns,
                                                                       result.duration_s)
            entry = self.ledger.settle(call.call_id, purpose, result.cost_usd, result.tokens, result.turns)
            clog.ours("call_finished", f"{purpose} · {result.status.value} · "
                                       f"{'$%.4f' % result.cost_usd if result.cost_usd is not None else 'cost n/a'}"
                                       f" · {result.turns or 0} turns",
                      purpose=purpose, round=round_, status=result.status.value, detail=result.detail,
                      model=result.model, session_id=result.session_id, cost_usd=result.cost_usd,
                      tokens=result.tokens, turns=result.turns, duration_s=result.duration_s,
                      structured=result.structured, result_text=result.result_text, ledger=entry)
            with self._lock:
                self.calls.append(call)
            if capture is not None:
                capture.extend(clog.events)
            if self.org is not None and role in {"parent", "contract_writer"}:
                self._parent_context(purpose, prompt, result.tokens)

            if self.cancel.is_set():  # the parent stopped while this call ran (its processes were killed)
                self.guard.after_call(clog.events, workdir, call.call_id)
                raise UnitStop(UnitStatus.cancelled, "cancelled: the unit or its parent stopped")
            if boxed:
                self.check_box(f"after the {purpose} call")
            problems = self.guard.after_call(clog.events, workdir, call.call_id)
            if problems:
                who = f" ({' · '.join(x for x in (worker, task_id) if x)})" if worker or task_id else ""
                self.log.ours("guard_blocked", f"outside_write{who}: {problems[0]}"[:120], kind="outside_write",
                              reason="files changed outside the run folder", problems=problems, call_id=call.call_id,
                              **tag)
                alarms.signal(self, "unsafe_action", problems[0], action="blocked")
                raise UnitStop(UnitStatus.guard_blocked, "; ".join(problems)[:500])
            if result.status in STOP_ON:
                status = STOP_ON[result.status]
                if status == UnitStatus.usage_limited:
                    self.gate.close(result.detail or "usage limit reached", call.call_id)
                if status in (UnitStatus.over_budget, UnitStatus.timed_out):
                    kind = "budget" if status == UnitStatus.over_budget else "time"
                    self.log.ours("guard_blocked", f"{kind}: {purpose} call stopped · {result.detail or ''}"[:120],
                                  kind=kind, reason=result.detail, call_id=call.call_id, **tag)
                    alarms.signal(self, "budget_exhausted", result.detail or kind, action="call stopped")
                raise UnitStop(status, result.detail or result.status.value)
            if purpose in ("work", "task"):
                alarms.from_worker(self, result.structured)
            return call, result


# ---------------------------------------------------------------------------
# The three parts of the unit
# ---------------------------------------------------------------------------

def _charter(ctx: Ctx) -> charter_mod.Charter:
    """S5: draft (one model call), ground (code), and stop if anything is unclear."""
    from kernel.functions import HUMAN, table_of
    goal = ctx.options["goal"]
    _call, res = ctx.call("charter", "charter", charter_mod.prompt(goal, ctx.clarifications),
                          schema=charter_mod.draft_schema(), workdir=ctx.sandbox.work)
    try:
        draft = charter_mod.CharterDraft.model_validate(res.structured or {})
    except ValidationError as e:
        raise UnitStop(UnitStatus.failed, f"the charter call gave no usable charter: {str(e)[:300]}")
    grounded, removed = charter_mod.ground(draft, goal, ctx.clarifications)
    missing = charter_mod.uncovered(grounded, goal)
    if removed or missing:
        # One repair call before anything is dropped (S5 gets to fix its own contract).
        ctx.log.ours("charter_repair", f"{len(removed)} item(s) failed grounding, {len(missing)} part(s) of the goal "
                                       f"uncovered: asking the charter writer to fix them", problems=removed,
                     uncovered=missing)
        _call, res2 = ctx.call("charter", "charter", charter_mod.repair_prompt(goal, ctx.clarifications, draft,
                                                                               removed, missing),
                               schema=charter_mod.draft_schema(), workdir=ctx.sandbox.work, round_=1)
        try:
            draft = charter_mod.CharterDraft.model_validate(res2.structured or {})
        except ValidationError:
            pass  # keep the first draft; grounding below removes what's still wrong
        grounded, removed = charter_mod.ground(draft, goal, ctx.clarifications)
        missing = charter_mod.uncovered(grounded, goal)
        if missing:
            ctx.log.ours("uncovered_goal", f"{len(missing)} part(s) of the goal no check quotes: {missing[0]}"[:120],
                         uncovered=missing)
    draft = grounded
    if removed:
        ctx.log.ours("invented_scope", f"removed {len(removed)} charter item(s): no real source in the goal, or tests ruled out",
                     removed=removed)
    limits = ctx.task.limits
    budget = charter_mod.Budget(usd=ctx.ledger.budget_usd, turns=ctx.ledger.budget_turns,
                                time_s=int(ctx.ledger.budget_s) if ctx.ledger.budget_s else None,
                                max_rework=limits.max_rework)
    charter = charter_mod.build(draft, goal, ctx.clarifications, budget)
    charter = charter_mod.with_tascoi(charter, unit_id=ctx.unit_id, owner=HUMAN,
                                     sources=[d.source_trace for d in charter.done_checks], suppliers=[],
                                     source_texts=[goal, *ctx.clarifications])
    questions = [q.model_dump() for q in charter.open_questions]
    if not questions and not charter.done_checks:
        questions = [{"question": "None of the done checks I could write are grounded in the goal. "
                                  "How will we know the job is done?", "source": ""}]
    (ctx.run_dir / "charter.json").write_text(json.dumps(charter.model_dump(), indent=2), encoding="utf-8")
    ctx.log.ours("charter_set", f"{len(charter.done_checks)} done checks · {charter.transformation}"[:120],
                 charter=charter.model_dump())
    table_of(ctx).add_unit(ctx.unit_id, None, charter, ctx.depth, ctx.may_unfold)
    if questions:
        raise NeedsHuman(questions)
    return charter


def _choose_mode(ctx: Ctx, charter: charter_mod.Charter):
    """One mode: the unit's agent chooses its tool (work_myself, hand_out, divide, ask_for_help,
    raise_alarm) from evidence the kernel computes, and the kernel checks it against the hard limits
    (kernel/choice.py). Returns (Choice with the old mode name, plan) as before."""
    from kernel import choice as choice_mod
    from kernel.tree import tree_of
    if ctx.options.get("mode") == "unfold" and not ctx.may_unfold:  # the debug flag can't force past the depth limit
        limit = tree_of(ctx).max_depth
        ctx.log.ours("guard_blocked", f"depth: {ctx.unit_id} may not unfold (depth limit {limit})", kind="depth",
                     reason=f"a unit at depth {ctx.depth} can't create children (max depth {limit})")
        alarms.signal(ctx, "unsafe_action", f"cannot unfold at depth {ctx.depth}", action="unfold refused")
        raise UnitStop(UnitStatus.guard_blocked, f"depth limit: {ctx.unit_id} may not unfold")
    return choice_mod.choose(ctx, charter)


def _work(ctx: Ctx, prompt: str, round_: int, resume: Call | None) -> tuple[Call, dict | None]:
    """S1: the Stage 0 worker, given the charter (or the audit's findings, on rework)."""
    if resume is not None:
        _config_guard(ctx.sandbox, ctx.log, when="before_resume", remove=True)
    call, res = ctx.call("work", "worker", prompt, schema=WORKER_SCHEMA, workdir=ctx.sandbox.work,
                         round_=round_, resume=resume)
    worker = res.structured if isinstance(res.structured, dict) else None
    ctx.log.ours("worker_result", f"claims {worker['status']}: {worker.get('summary', '')}"[:120] if worker
                 else f"no structured result ({res.status.value})",
                 round=round_, call_id=call.call_id, **(worker or {"status": None, "summary": res.result_text,
                                                                  "claims": []}))
    attempts = ctx.options.get("_proposed", 0)
    if (worker or {}).get("status") == "need_change" and ctx.escalate is not None and attempts < 2:
        proposal = worker.get("proposal") or {}
        ok, reason, now = ctx.escalate(ctx.unit_id, None, proposal)
        ctx.options["_proposed"] = 2 if ok else attempts + 1
        msg = (f"The parent unit ACCEPTED the interface change: {now.get('signature')} | {now.get('notes', '')}. "
               "The registry copy is updated. Finish your part with it." if ok else
               f"The parent unit REJECTED the interface change: {reason}. Keep the registry's interface and "
               "finish your part with it.")
        call, worker = _work(ctx, msg, round_, call)
    if (worker or {}).get("status") == "need_divide":  # one mode: divide mid-work (kernel/midwork.py)
        from kernel import midwork
        resumed = midwork.divide_unit(ctx, worker, call, round_)
        if resumed is not None:  # refused: the same worker finished the job itself
            call, worker = resumed
    return call, worker


def _ask_if_stuck(worker: dict | None, round_: int, call: Call) -> None:
    """A worker that says need_help is asking for a decision only a human can make: pause and
    ask, rather than sending it round the rework loop with nobody to answer."""
    if worker and worker.get("status") == "need_help":
        q = (worker.get("question") or "").strip() or worker.get("summary") or "The worker needs help."
        raise NeedsHuman([{"question": q, "source": "worker", "from": "worker", "round": round_}],
                         paused={"round": round_, "call_id": call.call_id})


def _answer_prompt(answer: str) -> str:
    return ("The user answered your question:\n<<<\n" + answer + "\n>>>\n\nContinue the same job under the same "
            "charter, taking the answer into account. Run the tests, then report as before.")


def _plant_gap(ctx: Ctx, charter: charter_mod.Charter) -> None:
    """Demo aid (labelled as such): hide the tests for the last done check after round 0, so the
    auditor has a real gap to catch. Never used unless asked for (--plant-gap)."""
    if not charter.done_checks:
        return
    dc = charter.done_checks[-1].id
    pat = re.compile(rf"\bdef (test_{dc})(_\w*|\b)", re.I)
    touched = []
    for p in ctx.sandbox.work.rglob("*.py"):
        if ".git" in p.parts:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        new = pat.sub(lambda m: f"def _gap_{m.group(1)[5:]}{m.group(2)}", text)
        if new != text:
            p.write_text(new, encoding="utf-8")
            touched.append(str(p.relative_to(ctx.sandbox.work)).replace("\\", "/"))
    ctx.log.ours("gap_planted", f"demo: hid the tests for {dc} in {len(touched)} file(s)", done_check=dc,
                 files=touched)


def _audit(ctx: Ctx, charter: charter_mod.Charter, round_: int) -> tuple[bool, list[dict], list[dict]]:
    from kernel.protocol import run_pending
    return _audit_at_checkpoint(ctx, run_pending(ctx, charter), round_)


def _finish_root_audit(ctx: Ctx, charter: charter_mod.Charter, round_: int, result: tuple) -> tuple:
    from kernel.protocol import observe

    if ctx.parent_unit_id is None and observe(ctx, force=True):
        # A rollback can restore the workspace and charter. Audit the restored result.
        return _audit(ctx, charter, round_)
    return result


def _audit_at_checkpoint(ctx: Ctx, charter: charter_mod.Charter, round_: int) -> tuple[bool, list[dict], list[dict]]:
    """S3*: code checks on a clean copy, then a fresh reviewer that never sees the transcript."""
    copy = ctx.sandbox.copy_work(f"audit-{round_}")
    _patch, _stats, changed = ctx.sandbox.diff()
    checks = audit.code_checks(copy, ctx.sandbox.base / f"audit-{round_}-scratch", charter, changed, ctx.owns)
    from kernel.functions import requires_quality_recheck
    if all(c["passed"] for c in checks) and requires_quality_recheck(ctx, ctx.unit_id):
        from sandbox.manager import safe_pytest

        rerun = ctx.sandbox.copy_work(f"audit-{round_}-quality")
        scratch = ctx.sandbox.base / f"audit-{round_}-quality-scratch"
        tests = safe_pytest(rerun, ["."], scratch, name="quality")
        deliverable = sorted({*changed, *audit.owned_files(rerun, ctx.owns)})
        checks.append({**audit.done_check_status(tests, rerun, scratch, charter, deliverable), "name": "quality_bar"})
    for c in checks:
        ctx.log.ours("check_result", f"{c['name']}: {'pass' if c['passed'] else 'FAIL'} · {c['detail']}"[:120],
                     round=round_, **c)
    findings: list[dict] = []
    if all(c["passed"] for c in checks):
        review_dir = ctx.sandbox.copy_work(f"review-{round_}")
        patch, _s, _c = ctx.sandbox.diff()
        _call, res = ctx.call("review", "reviewer", audit.review_prompt(charter, patch),
                              schema=audit.REVIEW_SCHEMA, workdir=review_dir, round_=round_)
        if isinstance(res.structured, dict):
            findings = [f for f in res.structured.get("findings", []) if isinstance(f, dict)]
            note = res.structured.get("summary")
        else:  # no review = not checked: never let that count as a pass
            findings = [{"what": f"the review did not complete ({res.status.value})", "evidence": res.detail or "",
                         "severity": "high", "done_check": ""}]
            note = None
        ctx.log.ours("review_findings", f"{len(findings)} findings · "
                                        f"{sum(f.get('severity') == 'high' for f in findings)} high",
                     round=round_, findings=findings, summary=note)
        skipped = None
    else:
        skipped = "code checks failed, so the review was skipped this round (it would cost a call)"
    passed, reasons = audit.verdict(checks, findings)
    ctx.log.ours("audit_verdict", f"{'PASS' if passed else 'FAIL'} · round {round_}" +
                 (f" · {reasons[0]}" if reasons else ""), passed=passed, round=round_, reasons=reasons,
                 review_skipped=skipped)
    return passed, checks, findings


# ---------------------------------------------------------------------------
# Running and continuing a unit
# ---------------------------------------------------------------------------

def _limits(task: Task, timeout_s: int | None) -> Limits:
    return Limits(timeout_s=timeout_s or task.limits.timeout_s, memory_mb=task.limits.memory_mb,
                  max_processes=task.limits.max_processes)


def _title(goal: str) -> str:
    line = next((l.strip() for l in goal.splitlines() if l.strip()), "")
    return line if len(line) <= 80 else line[:79] + "…"


def _goal(task: Task) -> str:
    goal = task.prompt()
    change = task.change()
    if change:  # docs/stage1_plan.md #7: the follow-up becomes part of the goal in unit mode
        goal += "\n\nThen, also:\n" + change
    return goal


MIN_RUN_USD, MAX_RUN_USD = 0.1, 20.0  # a run budget outside this is a typo, not a plan
MAX_RUN_S = 1800.0  # the whole run's wall clock: 30 minutes at most (nothing in the kernel optimises time yet)


def run_caps(lim, base_usd: float | None, timeout_s: int | None = None) -> tuple[int | None, float]:
    """The whole run's turn and time caps. Turns grow with the money budget: the task's default
    budget buys 2 x max_turns, a bigger budget the same turns per dollar. Found live (43ca9b27):
    $18 kept the 80-turn cap of a $2 run and stopped with 93% of its money left. Time is a
    fixed ceiling, MAX_RUN_S, whatever the budget."""
    turns = lim.unit_max_turns or (2 * lim.max_turns if lim.max_turns else None)
    if turns is not None and base_usd and lim.max_budget_usd and lim.max_budget_usd > base_usd:
        turns = math.ceil(turns * lim.max_budget_usd / base_usd)
    seconds = min(float(lim.unit_timeout_s or 3 * (timeout_s or lim.timeout_s)), MAX_RUN_S)
    return turns, seconds


def run_unit(task_id: str | None = None, *, goal: str | None = None, engine: str | None = None,
             model: str | None = None, timeout_s: int | None = None, keep: bool = False, check: bool = True,
             listener: Callable[[Event], None] | None = None, attempt: int = 1, retry_of: str | None = None,
             run_id: str | None = None, plant_gap: bool = False, mode: str = "auto",
             budget_usd: float | None = None) -> Outcome:
    """Run one unit, either on a demo task (`task_id`) or on someone's own words (`goal`):
    a goal starts from an empty folder and has no hidden acceptance tests. There are no modes: the
    unit's agent chooses its tool (kernel/choice.py). `mode` other than "auto" is the hidden debug/test
    flag that forces a tool (execute -> work_myself, delegate -> hand_out, unfold -> divide)."""
    if (task_id is None) == (goal is None):
        raise ValueError("give exactly one of task_id or goal")
    if mode not in mode_mod.MODES:
        raise ValueError(f"mode must be one of {mode_mod.MODES}")
    run_id = run_id or str(uuid.uuid4())
    unit_id = f"u-{run_id[:8]}"
    run_dir = config.RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    task = goal_task(goal, run_dir / "task") if goal is not None else load_task(task_id)
    base_usd = task.limits.max_budget_usd  # the task's own budget, before the user's
    if budget_usd is not None:  # the user's money budget for the whole run (New run / --budget)
        if not (MIN_RUN_USD <= budget_usd <= MAX_RUN_USD):
            raise ValueError(f"budget must be between ${MIN_RUN_USD} and ${MAX_RUN_USD}")
        task.limits.max_budget_usd = float(budget_usd)
    worker_rc = config.role_config("worker", engine=engine, model=model)
    log = EventLog(config.LOGS / f"{run_id}.events.jsonl", run_id, worker_rc.engine)
    log.unit_id = unit_id
    if listener:
        log.listeners.append(listener)
    lim = task.limits
    budget_turns, budget_s = run_caps(lim, base_usd, timeout_s)
    ledger = Ledger(budget_usd=lim.max_budget_usd, budget_turns=budget_turns, budget_s=budget_s)
    options = {"goal": _goal(task), "engine": engine, "model": model, "plant_gap": plant_gap, "check": check,
               "keep": keep, "timeout_s": timeout_s, "mode": mode}
    sandbox = LocalSandbox(run_id, limits=_limits(task, timeout_s))
    ctx = Ctx(task=task, run_id=run_id, unit_id=unit_id, log=log, sandbox=sandbox, ledger=ledger,
              guard=Guard(config.guard_roots()), run_dir=run_dir, options=options)

    roles = {r: config.role_config(r) for r in ("charter", "reviewer")}
    header = {
        "run_id": run_id, "task": task.id, "title": _title(options["goal"]), "mode": "unit", "unit_id": unit_id,
        "role": "worker", "work_mode_requested": "agent" if mode == "auto" else mode, "has_hidden_tests": task.acceptance.exists(),
        "engine": worker_rc.engine, "model_requested": worker_rc.model,
        "roles": {"charter": f"{roles['charter'].engine} {roles['charter'].model}",
                  "worker": f"{worker_rc.engine} {worker_rc.model}",
                  "reviewer": f"{roles['reviewer'].engine} {roles['reviewer'].model}"},
        "cli_version": None, "permission": None,
        "commits": {"task": versions.path_commit(task.path), "roles": versions.path_commit(config.ROLES),
                    "project": versions.project_commit()},
        "executor": "local", "image_digest": None, "host": versions.host_info(), "attempt": attempt,
        "retry_of": retry_of, "raw_log": str(config.LOGS / run_id), "events_log": str(log.path),
    }
    try:
        eng = make_engine(worker_rc.engine)
        ctx.engines[worker_rc.engine] = eng
        header["cli_version"] = eng.version(sandbox.executor(), str(config.ROOT))
        header["permission"] = eng.permission_summary(RunSpec(
            run_id=run_id, engine=worker_rc.engine, prompt="", role_prompt="", workdir=str(sandbox.work),
            tools=worker_rc.tools, deny_read=config.protected_paths()))
    except Exception as e:  # reported by the run itself below
        header["cli_version"] = None
        header["error"] = repr(e)
    (run_dir / "header.json").write_text(json.dumps(header, indent=2), encoding="utf-8")
    log.ours("run_started", f"{header['title'] if task.id == GOAL_TASK_ID else task.id} · worker {worker_rc.engine} {header['cli_version'] or '?'}",
             header=header)
    log.ours("unit_started", f"{unit_id} · budget ${ledger.budget_usd} · {ledger.budget_turns} turns · "
                             f"{int(ledger.budget_s)}s", unit_id=unit_id, parent_unit_id=None,
             goal=options["goal"], budget=ledger.summary(), max_rework=lim.max_rework, roles=header["roles"],
             plant_gap=plant_gap)
    return _drive(ctx)


def answer_unit(run_id: str, answer: str, *, listener: Callable[[Event], None] | None = None) -> Outcome:
    """Continue the same run with a clarification and any saved work or worker session."""
    state_path = config.RUNS / run_id / "unit.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state["status"] != UnitStatus.needs_human.value:
        raise ValueError(f"run {run_id[:8]} is {state['status']}, not waiting for an answer")
    task = load_task_dir(Path(state["task_dir"])) if state.get("task_dir") else load_task(state["task"])
    options = state["options"]
    log = EventLog(config.LOGS / f"{run_id}.events.jsonl", run_id, state["engine"])
    log.unit_id = state["unit_id"]
    if listener:
        log.listeners.append(listener)
    led = state["ledger"]
    ledger = Ledger(budget_usd=led["budget_usd"], budget_turns=led["budget_turns"], budget_s=led["budget_s"],
                    spent_usd=led["spent_usd"], spent_turns=led["spent_turns"], tokens=led.get("tokens") or {},
                    unknown_cost_calls=led.get("unknown_cost_calls", 0), elapsed_before=led["elapsed_s"])
    sandbox = LocalSandbox(run_id, limits=_limits(task, options.get("timeout_s")))
    if sandbox.base.exists():
        sandbox.delete()
    ctx = Ctx(task=task, run_id=run_id, unit_id=state["unit_id"], log=log, sandbox=sandbox, ledger=ledger,
              guard=Guard(config.guard_roots()), run_dir=config.RUNS / run_id, options=options,
              calls=[Call(**c) for c in state["calls"]], clarifications=[*state["clarifications"], answer],
              paused=state.get("paused"), checkpoint=state.get("checkpoint") or {})
    restructure_questions = [q for q in state.get("questions", []) if q.get("source") == "restructure" and "plan" in q]
    if restructure_questions:
        ctx.checkpoint["restructure_answer"] = {"questions": restructure_questions, "answer": answer}
        ctx.checkpoint["use_charter"] = True
    if any("unit_id" in q and q.get("source") in ("alarm", "s5", "chooser") for q in state.get("questions", [])):
        ctx.checkpoint["use_charter"] = True  # also resume alarm pauses saved by older kernels
    if units := ctx.checkpoint.get("units"):
        tree_of(ctx).units.update(units)
    if children := ctx.checkpoint.pop("children", None):
        tree_of(ctx).extra["paused_children"] = children
    log.ours("run_resumed", "continuing after a human answer")
    log.ours("human_answer", answer.splitlines()[0][:100] if answer.strip() else "(empty answer)", answer=answer,
             questions=state.get("questions", []))
    alarms.answered(ctx, state.get("questions", []))
    return _drive(ctx)


# A run that stopped for a resource or by a human's Stop keeps a resume point (its plan, finished
# tasks or children, and work folder) and can be continued, with more money if it ran short.
RESUMABLE = (UnitStatus.budget_short, UnitStatus.over_budget, UnitStatus.timed_out, UnitStatus.cancelled)


def continue_unit(run_id: str, *, add_usd: float = 0.0,
                  listener: Callable[[Event], None] | None = None) -> Outcome:
    """Continue a stopped run from where it left off: the same run id, its charter, its finished
    tasks (or children) and files; only what wasn't finished runs again. `add_usd` raises the
    money budget; turns grow with it (run_caps) and the clock gets a fresh MAX_RUN_S."""
    state_path = config.RUNS / run_id / "unit.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state["status"] not in {s.value for s in RESUMABLE}:
        raise ValueError(f"run {run_id[:8]} is {state['status']}: only a stopped run "
                         f"({', '.join(s.value for s in RESUMABLE)}) can be continued")
    if add_usd < 0:
        raise ValueError("add_usd can't be negative")
    checkpoint_ = state.get("checkpoint") or {}
    if not checkpoint_.get("use_charter"):
        checkpoint_ = rebuild_checkpoint(run_id)  # stopped by an older kernel: rebuilt from its event log
    task = load_task_dir(Path(state["task_dir"])) if state.get("task_dir") else load_task(state["task"])
    options = state["options"]
    led = state["ledger"]
    usd = round((led["budget_usd"] or 0.0) + add_usd, 4) if led["budget_usd"] is not None else None
    if usd is not None and usd > MAX_RUN_USD:
        raise ValueError(f"the run's whole budget would be ${usd}: at most ${MAX_RUN_USD}")
    base_usd = task.limits.max_budget_usd
    lim = task.limits.model_copy(update={"max_budget_usd": usd})
    turns, seconds = run_caps(lim, base_usd, options.get("timeout_s"))
    if turns is not None and led["budget_turns"] is not None:
        turns = max(turns, led["budget_turns"])
    log = EventLog(config.LOGS / f"{run_id}.events.jsonl", run_id, state["engine"])
    log.unit_id = state["unit_id"]
    if listener:
        log.listeners.append(listener)
    ledger = Ledger(budget_usd=usd, budget_turns=turns if led["budget_turns"] is not None else None,
                    budget_s=led["elapsed_s"] + seconds, spent_usd=led["spent_usd"], spent_turns=led["spent_turns"],
                    tokens=led.get("tokens") or {}, unknown_cost_calls=led.get("unknown_cost_calls", 0),
                    elapsed_before=led["elapsed_s"])
    sandbox = LocalSandbox(run_id, limits=_limits(task, options.get("timeout_s")))
    if sandbox.base.exists():
        sandbox.delete()
    ctx = Ctx(task=task, run_id=run_id, unit_id=state["unit_id"], log=log, sandbox=sandbox, ledger=ledger,
              guard=Guard(config.guard_roots()), run_dir=config.RUNS / run_id, options=options,
              calls=[Call(**c) for c in state["calls"]], clarifications=list(state["clarifications"]),
              paused=state.get("paused"), checkpoint=checkpoint_)
    if units := ctx.checkpoint.get("units"):
        tree_of(ctx).units.update(units)
    if children := ctx.checkpoint.pop("children", None):
        tree_of(ctx).extra["paused_children"] = children
    log.ours("run_resumed", f"continuing after {state['status']}" + (f" with ${add_usd:.2f} more" if add_usd else ""),
             reason="continue", stopped=state["status"], add_usd=add_usd, unit=ledger.summary())
    return _drive(ctx)


def rebuild_checkpoint(run_id: str) -> dict:
    """A resume point for a delegate run stopped before stops kept one (43ca9b27): the last
    accepted plan and the tasks that finished, from the event log; the files from final/."""
    events = read_events(config.LOGS / f"{run_id}.events.jsonl")
    run_dir = config.RUNS / run_id
    root = next((e.unit_id for e in events if e.type == "unit_started"), None)
    plan, done = None, set()
    for e in events:
        if e.unit_id != root:
            continue
        if e.type == "plan_proposed" and e.data.get("plan") and not e.data.get("errors"):
            plan = e.data["plan"]
        elif e.type == "task_status" and e.task_id:
            (done.add if e.data.get("status") == "done" else done.discard)(e.task_id)
    if plan is None or not (run_dir / "charter.json").is_file() or not (run_dir / "final").is_dir():
        raise ValueError(f"run {run_id[:8]} kept no resume point and its plan or files can't be found")
    plan = {k: v for k, v in plan.items() if k in ("tasks", "interfaces", "layout")}
    version = 1
    if (run_dir / "interfaces.json").is_file():
        version = json.loads((run_dir / "interfaces.json").read_text(encoding="utf-8")).get("version", 1)
    work = run_dir / "paused_work"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(run_dir / "final", work)
    return {"use_charter": True,
            "delegate": {"plan": plan, "done": sorted(done & {t["id"] for t in plan["tasks"]}),
                         "interfaces_version": version, "attempts": {}, "notes": {}, "kinds": {}, "proposed": {},
                         "replans": 0, "audit_round": 0, "fix_shares": {}}}


def _structure(ctx: Ctx) -> dict | None:
    org = ctx.org
    if org is None or not hasattr(org, "summary"):
        return None
    try:
        return org.summary()
    except Exception as e:  # noqa: BLE001  a report section must never sink the report
        return {"error": repr(e)}


def after_charter(ctx: Ctx, charter: charter_mod.Charter) -> tuple:
    """Choose the mode, do the work, audit it. Shared by the root unit and (Stage 3) children.
    Returns (status, detail, passed, checks, findings, rounds, worker)."""
    from kernel.functions import table_of
    from kernel.protocol import attach_tasks, restore_carves
    ctx.charter = charter
    table = table_of(ctx)
    if ctx.parent_unit_id is None and not (ctx.checkpoint.get("use_charter") and ctx.unit_id in table.rows):
        table.add_unit(ctx.unit_id, None, charter, ctx.depth, ctx.may_unfold)
    s4.requirements(ctx, charter)
    restore_carves(ctx)
    assigned = attach_tasks(ctx, charter)
    if assigned is not None:
        mode, plan = "delegate", assigned.tg
    elif saved := ctx.checkpoint.get("delegate"):
        mode, plan = "delegate", delegate.Delegation.restore_plan(ctx, saved)
    elif saved := ctx.checkpoint.get("unfold"):
        mode, plan = "unfold", mode_mod.Decision(**saved["decision"])
    elif saved := ctx.checkpoint.get("work"):
        call = next(c for c in ctx.calls if c.call_id == saved["call_id"])
        return _execute_rounds(ctx, charter, call.round, call, saved["worker"])
    else:
        choice, plan = _choose_mode(ctx, charter)
        mode = choice.mode
    if mode == "unfold":  # Stage 3: children with their own charters; the parent integrates
        from kernel import org
        ctx.org = org.Unfolding(ctx, charter, plan, _audit)
        passed, checks, findings, rounds = ctx.org.run()
        passed, checks, findings = _finish_root_audit(ctx, charter, rounds, (passed, checks, findings))
        return (UnitStatus.done if passed else UnitStatus.failed,
                None if passed else f"the integration audit still fails after {rounds} fix round(s)",
                passed, checks, findings, rounds, None)
    if mode == "delegate":  # Stage 2: planner + parallel task workers; the unit decides
        ctx.delegation = assigned or delegate.Delegation(ctx, charter, plan, _audit)
        passed, checks, findings, rounds = ctx.delegation.run()
        passed, checks, findings = _finish_root_audit(ctx, charter, rounds, (passed, checks, findings))
        return (UnitStatus.done if passed else UnitStatus.failed,
                None if passed else f"the whole-result audit still fails after {rounds} fix round(s)",
                passed, checks, findings, rounds, None)
    work_call, worker = _work(ctx, charter_mod.for_worker(charter), 0, None)
    if ctx.options.get("plant_gap"):
        _plant_gap(ctx, charter)
    return _execute_rounds(ctx, charter, 0, work_call, worker)


def _execute_rounds(ctx: Ctx, charter: charter_mod.Charter, first: int, work_call: Call, worker: dict | None
                    ) -> tuple:
    """Stage 1: audit, rework at most N rounds."""
    status, detail, passed, checks, findings, rounds = UnitStatus.failed, None, None, [], [], first
    for round_ in range(first, ctx.task.limits.max_rework + 1):
        rounds = round_
        if ctx.parent_unit_id is None:
            ctx.checkpoint["work"] = {"call_id": work_call.call_id, "worker": worker}
        alarms.poll(ctx)
        _ask_if_stuck(worker, round_, work_call)
        if ctx.parent_unit_id is None:
            alarms.check_pause(ctx)
        passed, checks, findings = _audit(ctx, charter, round_)
        advice = s4.audit_feedback(ctx, charter, passed, checks, findings)
        alarms.poll(ctx)
        if passed or round_ == ctx.task.limits.max_rework:
            passed, checks, findings = _finish_root_audit(ctx, charter, round_, (passed, checks, findings))
        if passed:
            status = UnitStatus.done
            break
        if round_ == ctx.task.limits.max_rework:
            status, detail = UnitStatus.failed, f"audit still failing after {round_} rework round(s)"
            if advice and ctx.parent_unit_id:
                s4.retry_note(ctx, ctx.unit_id, advice)
            break
        ctx.log.ours("rework_sent", f"round {round_ + 1}: {len([c for c in checks if not c['passed']])} failed "
                                    f"checks, {len(findings)} findings", round=round_ + 1,
                     failed_checks=[c["name"] for c in checks if not c["passed"]], findings=findings)
        prompt = audit.rework_prompt(round_ + 1, checks, findings)
        work_call, worker = _work(ctx, f"{prompt}\n\n{advice}" if advice else prompt, round_ + 1, work_call)
    return status, detail, passed, checks, findings, rounds, worker


def _drive(ctx: Ctx) -> Outcome:
    log, sandbox, task, opts = ctx.log, ctx.sandbox, ctx.task, ctx.options
    status = UnitStatus.infra_error
    detail: str | None = None
    tests: dict | None = None
    checks: list[dict] = []
    findings: list[dict] = []
    passed: bool | None = None
    worker: dict | None = None
    questions: list[dict] = []
    rounds = 0
    notes: list[str] = []
    charter: charter_mod.Charter | None = None
    tree_of(ctx)  # made up front, so the run can be cancelled by id from its first event
    try:
        from kernel.protocol import restore_checkpoint
        restore_checkpoint(ctx)
        info = sandbox.create()
        start = sandbox.setup(task.starter)
        log.ours("sandbox_created", f"{info['kind']} {info['workdir']}", **info, start_commit=start)
        log.ours("limits_set", ", ".join(f"{k}={v}" for k, v in sandbox.limits.as_dict().items()),
                 **sandbox.limits.as_dict(), max_turns=task.limits.max_turns,
                 max_budget_usd=task.limits.max_budget_usd, unit=ctx.ledger.summary())

        charter_path = ctx.run_dir / "charter.json"
        if ctx.paused or (ctx.checkpoint.get("use_charter") and charter_path.is_file()):
            charter = charter_mod.Charter.model_validate_json(charter_path.read_text(encoding="utf-8"))
            charter = charter.model_copy(update={"clarifications": ctx.clarifications})
            charter_path.write_text(charter.model_dump_json(indent=2), encoding="utf-8")
            saved_work = ctx.run_dir / "paused_work"
            if ctx.paused or saved_work.is_dir():
                sandbox.restore_work(saved_work)
        if ctx.checkpoint.get("restructure_answer") and not ctx.checkpoint.get("unfold"):
            from kernel.orggraph import OrgGraph

            graph_path = ctx.run_dir / "orggraph.json"
            if graph_path.is_file():
                tree_of(ctx).og = OrgGraph(ctx.unit_id, graph_path,
                                           saved=json.loads(graph_path.read_text(encoding="utf-8")))
            ctx.charter = charter
            alarms.resume_restructures(ctx)
        if ctx.paused:  # continuing a worker that asked the human something
            paused, ctx.paused = ctx.paused, None
            prev = next(c for c in ctx.calls if c.call_id == paused["call_id"])
            first = paused["round"]
            work_call, worker = _work(ctx, _answer_prompt(ctx.clarifications[-1]), first, prev)
            status, detail, passed, checks, findings, rounds, worker = _execute_rounds(ctx, charter, first, work_call,
                                                                                      worker)
        else:
            if charter is None:
                charter = _charter(ctx)
            status, detail, passed, checks, findings, rounds, worker = after_charter(ctx, charter)
        alarms.check_pause(ctx)
    except NeedsHuman as nh:
        status, questions = UnitStatus.needs_human, nh.questions
        detail = f"{len(questions)} open question(s)"
        if nh.paused:
            ctx.paused = nh.paused
        if not alarms.pending(ctx):  # Run-wide pauses are logged after the queues finish unwinding.
            log.ours("needs_human", f"{'worker asks' if nh.paused else str(len(questions)) + ' question(s)'}: "
                                    f"{questions[0]['question']}"[:120],
                     questions=questions, asked_by="worker" if nh.paused else "charter", paused=nh.paused)
    except UnitStop as stop:
        status, detail = stop.status, stop.reason
        notes.append(f"stopped: {stop.reason}")
    except Exception as e:  # our own bug or a broken environment: never blame the agent
        status, detail = UnitStatus.infra_error, f"kernel error: {e!r}"
        log.ours("infra_error", detail, detail=detail, trace=traceback.format_exc()[-2000:])

    alarms.poll(ctx, ctx.org._handle_alarm if ctx.org is not None else None)
    # Queues have drained, so this includes questions raised by calls that were already running.
    alarm_questions = alarms.pending(ctx)
    if ctx.cancel.is_set() and status == UnitStatus.needs_human:
        status, detail, questions = UnitStatus.cancelled, "cancelled while waiting for a human", []
    elif alarm_questions and not ctx.cancel.is_set():
        status, questions = UnitStatus.needs_human, alarm_questions
        ctx.checkpoint["use_charter"] = True
        detail = f"{len(questions)} open question(s)"
        log.ours("needs_human", questions[0]["question"][:120], questions=questions,
                 asked_by=questions[0]["source"], paused=ctx.paused)

    # --- the end of the unit: freeze, report, then the outside measure --------------------
    try:
        stats = None
        resumable = status in RESUMABLE and charter is not None and ctx.parent_unit_id is None
        if resumable:  # a stop keeps a resume point: `continue_unit` runs only what wasn't finished
            ctx.checkpoint["use_charter"] = True
        if (status == UnitStatus.needs_human and (ctx.paused or ctx.checkpoint.get("use_charter"))) or resumable:
            from kernel.protocol import save_checkpoint
            _save_pause(ctx)
            tree = tree_of(ctx)
            ctx.checkpoint["units"] = tree.units
            ctx.checkpoint["children"] = tree.extra.get("paused_children", {})
            save_checkpoint(ctx)
        if sandbox.work.exists() and status != UnitStatus.needs_human:
            _config_guard(sandbox, log, when="freeze", remove=False)
            stats = sandbox.freeze(ctx.run_dir)
            log.ours("freeze_done", f"{stats['files_changed']} files +{stats['lines_added']} -{stats['lines_deleted']}",
                     **stats)
        evidence = {"diff": str(ctx.run_dir / "diff.patch") if stats else None,
                    "events_log": str(log.path), "raw_logs": [c.raw_log for c in ctx.calls],
                    "audit_tests": "check_result events (own_tests)", "acceptance": str(ctx.run_dir / "tests.json")}
        rep = report_mod.build(unit_id=ctx.unit_id, run_id=ctx.run_id, status=status,
                               charter=charter.model_dump() if charter else None, checks=checks, findings=findings,
                               verdict_passed=passed, rounds=rounds, ledger=ctx.ledger.summary(), worker=worker,
                               questions=questions, evidence=evidence, notes=notes,
                               delegation=ctx.delegation.summary() if ctx.delegation else None,
                               structure=_structure(ctx), alarms=alarms.summary(ctx))
        if rep["summary_mismatch"]:
            log.ours("report_mismatch", f"summary vs checks: {rep['summary_mismatch']}", kind="summary",
                     claimed=rep["claimed_status"], actual=status.value)
        (ctx.run_dir / "report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
        log.ours("unit_report", f"{status.value} · ${ctx.ledger.spent_usd:.4f} of ${ctx.ledger.budget_usd} (est.)",
                 report=rep)
        log.ours("unit_finished", status.value, status=status.value, detail=detail)

        if opts.get("check", True) and stats is not None and task.acceptance.exists():
            tests = sandbox.check(ctx.run_dir / "final", task.acceptance, ctx.run_dir)
            log.ours("tests_checked", f"{tests['passed']}/{tests['total']} passed",
                     **{k: tests[k] for k in ("total", "passed", "failed", "errors", "skipped", "exit_code")},
                     cases=tests["cases"])
            all_pass = tests["total"] > 0 and tests["passed"] == tests["total"]
            if status == UnitStatus.done and not all_pass:
                log.ours("report_mismatch", f"unit said done; hidden tests {tests['passed']}/{tests['total']}",
                         kind="acceptance", claimed=status.value, actual=f"{tests['passed']}/{tests['total']}")
        totals = _totals(ctx.calls)
        log.ours("run_finished", f"{status.value}" + (f" · {detail[:80]}" if detail else ""), status=status.value,
                 detail=detail, mode="unit", calls=len(ctx.calls), invocations=len(ctx.calls),
                 model=next((c.model for c in ctx.calls if c.purpose == "work"), None), **totals,
                 ledger=ctx.ledger.summary())
    except Exception as e:
        status, detail = UnitStatus.infra_error, f"kernel error at the end of the unit: {e!r}"
        log.ours("infra_error", detail, detail=detail, trace=traceback.format_exc()[-2000:])
        log.ours("run_finished", f"infra_error · {detail[:80]}", status=status.value, detail=detail, mode="unit")
    finally:
        for name, eng in ctx.engines.items():
            cleanup = getattr(eng, "cleanup", None)  # e.g. Codex: delete the per-run CODEX_HOME
            if cleanup:
                try:
                    note = cleanup(ctx.run_id)
                    if note:
                        log.agent(AgentEvent(type="notice", summary=note[:100], data={"auth_refresh": note, "is_error": True}))
                except Exception as e:
                    log.agent(AgentEvent(type="notice", summary=f"engine cleanup failed: {e!r}"[:100]))
        _save_state(ctx, status, questions)
        if opts.get("keep"):
            sandbox.executor().close()
        else:
            leftovers = sandbox.delete()
            log.ours("sandbox_deleted", str(sandbox.base) + (f" · {len(leftovers)} paths left behind" if leftovers else ""),
                     leftovers=leftovers)
        log.ours("run_closed", status.value)
        tree_of(ctx).close()
        _index(log.path)
    return Outcome(ctx.run_id, status, tests, detail)


def _index(path: Path) -> None:
    """The index is disposable (`vsm reindex` rebuilds it): a failure here never fails the run."""
    try:
        con = store.connect(config.DB)
        try:
            store.index_run(con, path)
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001
        print(f"warning: could not update the index ({e!r}); run `vsm reindex`")


def _totals(calls: list[Call]) -> dict:
    costs = [c.cost_usd for c in calls if c.cost_usd is not None]
    toks = [c.tokens for c in calls if c.tokens]
    return {"cost_usd": round(sum(costs), 6) if costs else None,
            "tokens": {k: sum((t.get(k) or 0) for t in toks) for k in toks[0]} if toks else None,
            "turns": sum(c.turns or 0 for c in calls),
            "duration_s": round(sum(c.duration_s or 0 for c in calls), 2)}


def _save_pause(ctx: Ctx) -> None:
    ctx.sandbox.save_work(ctx.run_dir / "paused_work")
    if ctx.delegation is not None:
        ctx.checkpoint["delegate"] = ctx.delegation.checkpoint()
    if ctx.org is not None:
        ctx.checkpoint["unfold"] = ctx.org.checkpoint()


def _save_state(ctx: Ctx, status: UnitStatus, questions: list[dict]) -> None:
    """unit.json: a convenience copy (the events are the source of truth), and what
    answer_unit needs to continue a paused unit."""
    state = {"unit_id": ctx.unit_id, "parent_unit_id": None, "run_id": ctx.run_id, "task": ctx.task.id,
             "task_dir": str(ctx.task.path) if ctx.task.id == GOAL_TASK_ID else None,
             "engine": ctx.log.engine, "status": status.value, "goal": ctx.options["goal"],
             "clarifications": ctx.clarifications, "questions": questions, "options": ctx.options,
             "ledger": ctx.ledger.summary() | {"tokens": ctx.ledger.tokens},
             "calls": [c.model_dump() for c in ctx.calls], "paused": ctx.paused,
             "checkpoint": ctx.checkpoint if status == UnitStatus.needs_human or (
                 status in RESUMABLE and ctx.checkpoint.get("use_charter")) else {}}
    (ctx.run_dir / "unit.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


def run_unit_with_retries(task_id: str | None = None, **kw) -> list[Outcome]:
    """Rule 9: only infra_error is retried automatically (at most twice), each as a new run.
    usage_limited stops and reports (re-run after the reset); auth_error is never retried."""
    run_id = kw.pop("run_id", None)
    outcomes = [run_unit(task_id, **kw, run_id=run_id)]
    while outcomes[-1].status == UnitStatus.infra_error and len(outcomes) <= 2:
        outcomes.append(run_unit(task_id, **kw, attempt=len(outcomes) + 1, retry_of=outcomes[0].run_id))
    return outcomes
