"""Stage 2: delegate mode. The unit plans, hands tasks to parallel workers, checks each one,
merges, and audits the whole. It keeps every decision; workers are extra hands.

Steps live here in order: plan (step 2), S2 rules (kernel/s2.py, step 3), packets and
workers (step 4), the scheduler (kernel/scheduler.py, step 5), integration (step 6).
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import TYPE_CHECKING

from kernel import alarms, charter as charter_mod, config, diagnosis, loadmeter, mode as mode_mod, plan as plan_mod, s2, s4
from kernel.checkpoint import at_safe_point, safe_point
from kernel.midwork import DIVIDE_SCHEMA
from kernel.guard import EscapeWatch, ownership_violations
from kernel.scheduler import Scheduler
from kernel.unit import UnitStatus
from log.events import Event
from sandbox.manager import IGNORED_NAMES, _copy_tree, _rmtree, snapshot_files

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx


def folder_files(root) -> list[str]:
    out = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(part in {".git", "__pycache__", ".pytest_cache"} for part in p.relative_to(root).parts):
            out.append(rel)
    return out[:200]


def make_plan(ctx: "Ctx", charter: charter_mod.Charter, accept: bool = True, reserve_usd: float | None = None,
              reserve_turns: int | None = None) -> tuple[plan_mod.TaskGraph | None, str | None]:
    """One planner call, code validation, at most one repair call. (graph, None) or (None, why).
    `accept=False` (a speculative plan): nothing is saved or accepted until `decide` uses it."""
    limits = ctx.task.limits
    work = ctx.sandbox.work
    call, res = ctx.call("plan", "planner", plan_mod.prompt(charter, folder_files(work), limits.max_tasks),
                         schema=plan_mod.plan_schema(), workdir=work, reserve_usd=reserve_usd,
                         reserve_turns=reserve_turns)
    plan, errors = plan_mod.parse(res.structured)
    if plan is not None:
        errors = plan_mod.validate(plan, charter, limits.max_tasks)
    ctx.log.ours("plan_proposed", _plan_line(plan, errors, 0), round=0, call_id=call.call_id,
                 plan=plan.model_dump() if plan else None, errors=errors,
                 width=plan_mod.width(plan_mod.graph(plan)) if plan else 0)
    if errors:
        call, res = ctx.call("plan", "planner", plan_mod.repair_prompt(errors), schema=plan_mod.plan_schema(),
                             workdir=work, round_=1, resume=call, reserve_usd=reserve_usd, reserve_turns=reserve_turns)
        plan, errors = plan_mod.parse(res.structured)
        if plan is not None:
            errors = plan_mod.validate(plan, charter, limits.max_tasks)
        ctx.log.ours("plan_proposed", _plan_line(plan, errors, 1), round=1, call_id=call.call_id,
                     plan=plan.model_dump() if plan else None, errors=errors,
                     width=plan_mod.width(plan_mod.graph(plan)) if plan else 0)
    if errors or plan is None:
        return None, f"{len(errors)} problem(s) left after one repair: {errors[0] if errors else 'no plan'}"
    tg = plan_mod.TaskGraph(plan, ctx.run_dir / "taskgraph.json")
    if accept:
        _accept(ctx, tg)
    return tg, None


def _accept(ctx: "Ctx", tg: plan_mod.TaskGraph) -> None:
    tg.save()
    ctx.log.ours("plan_accepted", f"{len(tg.plan.tasks)} tasks · width {tg.width} · "
                                  f"{len(tg.plan.interfaces)} interfaces", taskgraph=tg.to_json())


PREFETCH_MAX_USD = 1.0  # the planner call's held share while the activity model runs (live planner calls: $0.07-0.11)


def start_prefetch(ctx: "Ctx", charter: charter_mod.Charter) -> None:
    """Start the planner call now (it needs only the charter); wait until it holds its share, so the
    activity model's call (which holds all that's left) can't starve it."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    left = ctx.ledger.left_usd()
    share = PREFETCH_MAX_USD if left is None else round(min(PREFETCH_MAX_USD, left * 0.25), 6)
    from kernel import config
    turns_left = ctx.ledger.left_turns()  # found in the fake 3-level run: holding all turns starved the activity call
    role_turns = config.role_config("planner").max_turns
    turns = None if turns_left is None else max(1, min(role_turns or turns_left, turns_left // 4))
    before = len(ctx.ledger.reserved)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="plan-prefetch")
    ctx.plan_prefetch = pool.submit(make_plan, ctx, charter, False, share, turns)
    pool.shutdown(wait=False)
    deadline = time.monotonic() + 10
    while len(ctx.ledger.reserved) <= before and not ctx.plan_prefetch.done() and time.monotonic() < deadline:
        time.sleep(0.01)


def drop_prefetch(ctx: "Ctx") -> None:
    fut, ctx.plan_prefetch = ctx.plan_prefetch, None
    if fut is not None:
        try:
            fut.result()
        except Exception:  # noqa: BLE001  unused anyway; its spend is in the ledger
            pass


def _plan_line(plan, errors: list[str], round_: int) -> str:
    head = f"plan{' (repair)' if round_ else ''}: "
    if plan is None:
        return (head + f"unusable · {errors[0] if errors else ''}")[:120]
    w = plan_mod.width(plan_mod.graph(plan))
    return (head + f"{len(plan.tasks)} tasks · width {w}" + (f" · {len(errors)} problem(s): {errors[0]}"
                                                               if errors else " · valid"))[:120]


def decide(ctx: "Ctx", charter: charter_mod.Charter, choice: mode_mod.Choice
           ) -> tuple[mode_mod.Choice, plan_mod.TaskGraph | None]:
    """For a delegate candidate: plan, then settle the mode by the plan's validity and width."""
    fut, ctx.plan_prefetch = ctx.plan_prefetch, None
    try:
        tg, problem = fut.result() if fut is not None else make_plan(ctx, charter)
        if fut is not None and tg is not None:
            _accept(ctx, tg)
    except Exception as e:  # noqa: BLE001  a speculative plan that failed: plan now, as before
        from kernel.unit_runner import UnitStop
        if fut is None or (isinstance(e, UnitStop) and ctx.cancel.is_set()):
            raise
        tg, problem = make_plan(ctx, charter)
    final = mode_mod.after_plan(choice, tg is not None, tg.width if tg else 0, problem)
    return final, (tg if final.mode == "delegate" else None)


# ---------------------------------------------------------------------------
# Step 4: packets and stateless task workers
# ---------------------------------------------------------------------------

CAUSES = ["missing_context", "missing_dependency", "bad_interface", "too_big", "tool_problem", "other", "none"]
TASK_SCHEMA = {
    "title": "task_result",
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "failed", "need_help", "need_change", "need_divide"]},
        "summary": {"type": "string", "description": "2-3 lines: what you did and how you checked it"},
        "failure_cause": {"type": "string", "enum": CAUSES, "description": "why it failed ('none' when done)"},
        "extra_reads": {"type": "array", "items": {"type": "string"},
                        "description": "files you had to read that your packet didn't list"},
        "proposal": {"type": "object", "description": "only with need_change",
                     "properties": {"interface": {"type": "string"}, "change": {"type": "string"},
                                    "why": {"type": "string"}}},
        "question": {"type": "string", "description": "only with need_help"},
        "divide": DIVIDE_SCHEMA,
        "alarm": alarms.SCHEMA,
    },
    "required": ["status", "summary"],
}
MIN_TASK_USD = 0.05
MIN_TASK_TURNS = 8
# What one integration audit needs, held back from a fix round instead of a whole extra share.
# The audit's model call is one reviewer call: live reviewer calls take 2 turns (structured
# output) and $0.01-0.05 (62fd9a8d: $0.0108, 2 turns). 4 turns / $0.10 covers one with margin;
# the code checks cost nothing from the ledger.
AUDIT_RESERVE_USD = 0.10
AUDIT_RESERVE_TURNS = 4


def short_detail(short: dict, what: str = "a task's share") -> str:
    """The run detail of a budget_short stop: which resource was short, what's left, what's needed."""
    fmt = (lambda v: f"${v:.2f}") if short["resource"] == "usd" else (lambda v: str(v))
    return (f"not enough budget left for {what} ({short['resource']}: {fmt(short['left'])} left, "
            f"needs {fmt(short['needs'])})")


def budget_stop(ledger, short: str):
    """The stop for a share that can't be reserved: over_budget only if the budget really is gone
    (the ledger would refuse the next call: money or turns spent, or overspent), else budget_short."""
    gone = ledger.refuse_reason()
    if gone is not None and gone[0] in ("budget", "turns"):
        return UnitStopType()(UnitStatus.over_budget, f"{gone[1]}; {short}")
    return UnitStopType()(UnitStatus.budget_short, short)


def split_fixes(problems: dict[str, list[str]], usd: float | None, turns: int | None, *, floor_usd: float,
                floor_turns: int, reserve_usd: float = AUDIT_RESERVE_USD, reserve_turns: int = AUDIT_RESERVE_TURNS,
                order: list[str] | None = None, cap_turns: int | None = None
                ) -> tuple[dict[str, tuple[float | None, int | None]], list[str], dict | None]:
    """Size a fix round from what is left: keep one audit's reserve, split the rest over the fix
    targets, never below the floor. If not all reach it, the ones with the most problems run (ties:
    plan order) and the rest are skipped. Returns ({target: (usd, turns)}, skipped, short), where
    `short` names the resource that cut the round ({resource, left, needs}) or is None."""
    order = order or list(problems)
    ranked = sorted(problems, key=lambda t: (-len(problems[t]), order.index(t) if t in order else len(order)))
    free_usd = None if usd is None else max(0.0, usd - reserve_usd)
    free_turns = None if turns is None else max(0, turns - reserve_turns)
    short = None
    n = len(ranked)
    while n > 0:
        su = None if free_usd is None else round(free_usd / n, 4)
        st = None if free_turns is None else free_turns // n
        if su is not None and su < floor_usd:
            short = short or {"resource": "usd", "left": round(usd, 4), "needs": round(reserve_usd + floor_usd * n, 4)}
        elif st is not None and st < floor_turns:
            short = short or {"resource": "turns", "left": turns, "needs": reserve_turns + floor_turns * n}
        else:
            break
        n -= 1
    shares = {}
    for t in ranked[:n]:
        su = None if free_usd is None else round(free_usd / n, 4)
        st = None if free_turns is None else free_turns // n
        if st is not None and cap_turns:
            st = min(st, cap_turns)
        shares[t] = (su, st)
    return shares, ranked[n:], short


def packet(charter: charter_mod.Charter, t: "plan_mod.TaskSpec", ifaces: "s2.Interfaces", layout: str,
           note: str | None = None) -> str:
    """Everything one task worker gets. Narrow on purpose: its task, the interfaces, its files,
    and a charter excerpt (the transformation and the constraints)."""
    dcs = {d.id: d for d in charter.done_checks}
    fmt = lambda i: f"- {i.name} ({i.kind}): {i.signature}" + (f" | {i.notes}" if i.notes else "")
    provides = [fmt(ifaces.items[n]) for n in t.interfaces.provides if n in ifaces.items]
    uses = [fmt(ifaces.items[n]) + f" [from {ifaces.items[n].owner}]" for n in t.interfaces.uses if n in ifaces.items]
    lines = [f"YOUR TASK: {t.id} — {t.title}", "", "GOAL:", t.goal, "",
             "THE WHOLE JOB (context only; other workers do the other parts):", charter.transformation, ""]
    if charter.constraints:
        lines += ["CONSTRAINTS:", *[f"- {c.text}" for c in charter.constraints], ""]
    if charter.clarifications:
        lines += ["CLARIFICATIONS from the user:", *[f"- {answer}" for answer in charter.clarifications], ""]
    if t.done_checks:
        lines += ["DONE CHECKS YOUR PART MUST MEET:", *[f"- {d}: {dcs[d].test_idea}" for d in t.done_checks if d in dcs],
                  ""]
    lines += [f"YOUR TEST: write {t.check.test_file} ({t.check.what}). A test for done check dcN is named "
              "test_dcN_<something>. It must exercise your real code, never a copy of it, and must not skip.", ""]
    if any(plan_mod.norm_path(o).endswith((".js", ".mjs", ".html")) for o in t.owns):
        lines += ["YOUR PART HAS JAVASCRIPT: keep its logic in plain ES modules (.mjs, no bundler, no npm) and test "
                  "it with a *.test.mjs you own that imports the SHIPPED module and runs with `node --test <file>` "
                  "(done check id in each test name, e.g. test('dcN: ...')); your pytest test runs that file with "
                  "subprocess. Reading a source file as text and checking that strings exist is not a test.", ""]
    lines += ["FILES YOU OWN (the only files you may create or change):", *[f"- {o}" for o in t.owns], ""]
    if t.reads:
        lines += ["FILES TO READ:", *[f"- {r}" for r in t.reads], ""]
    lines += [f"RUN YOUR TEST with exactly: python -m pytest -q {norm_test(t)}  (you may pipe it into tail -n 30). "
              "You are already in the project folder: no cd, no absolute paths.",
              "Your test may import only your own files and the files listed under FILES TO READ.", ""]
    lines += ["INTERFACES YOU PROVIDE (implement exactly):", *(provides or ["- (none)"]), "",
              "INTERFACES YOU USE (call exactly as written; they exist or will exist):", *(uses or ["- (none)"]),
              f"All interfaces are in {s2.INTERFACES_FILE} (read-only).", ""]
    if layout:
        lines += ["LAYOUT:", layout, ""]
    if note:
        lines += ["NOTE FROM THE COORDINATOR:", note, ""]
    lines += ["Finish with status done only if your test passes. If an interface can't work as written, finish "
              "with need_change and a proposal {interface, change, why}. If you fail, give failure_cause."]
    return "\n".join(lines)


def norm_test(t: "plan_mod.TaskSpec") -> str:
    return plan_mod.norm_path(t.check.test_file)


def rework_note(tid: str, checks: list[dict]) -> str:
    bad = [c for c in checks if not c["passed"]]
    return (f"YOUR TASK: {tid} (rework)\nThe kernel checked your task on the merged project and it failed:\n" +
            "\n".join(f"- {c['name']}: {c['detail']}" for c in bad) +
            ("\n\nTest output:\n" + bad[0].get("output_tail", "")[-1500:] if bad and bad[0].get("output_tail") else "") +
            "\n\nFix it in your owned files, run your test, and report again.")


# ---------------------------------------------------------------------------
# Steps 4-6: running the plan
# ---------------------------------------------------------------------------

@dataclass
class TaskRun:
    tid: str
    lane: str
    status: str  # done | failed | need_help | need_change; a promoted task: paused | requeue (kernel/midwork.py)
    cause: str | None = None
    summary: str = ""
    proposal: dict | None = None
    question: str | None = None
    stop: Exception | None = None  # a UnitStop raised inside the worker's thread
    error: BaseException | None = None  # our own bug: re-raised in the main thread


class Delegation:
    """One delegate run: the decisions (start, accept, block, replan, fix) all happen in the
    thread that calls run(); worker threads only run calls, copy back and check."""

    def __init__(self, ctx: "Ctx", charter: charter_mod.Charter, tg: plan_mod.TaskGraph, audit_fn):
        self.ctx, self.charter, self.tg, self.audit_fn = ctx, charter, tg, audit_fn
        lim = ctx.task.limits
        conc = int((config.load_engines().get("scheduler") or {}).get("concurrency") or 3)
        self.concurrency = max(1, min(conc, lim.max_parallel))
        self.sched = Scheduler(tg, self.concurrency)
        self.ifaces = s2.Interfaces(tg.plan.interfaces, ctx.run_dir / s2.INTERFACES_FILE)
        self.merge_lock = threading.RLock()
        self.attempts: dict[str, int] = {}
        self.notes: dict[str, str] = {}
        self.kinds: dict[str, str] = {}  # task | fix | requeue
        self.proposed: dict[str, int] = {}
        self.waiting_logged: set[str] = set()
        self.promised: dict[str, tuple] = {}  # tid -> the share handed to a running task (till handled)
        self.replans = 0
        self.stale: set[str] = set()  # running tasks whose interface changed under them (S5)
        self.fixing = False  # inside an integration round: a failed fix task doesn't replan (S6)
        self.fix_shares: dict[str, tuple] = {}  # tid -> its share in the current fix round (split_fixes)
        self.short: dict | None = None  # why the last share couldn't be given: {resource, left, needs}
        self.stop: Exception | None = None
        self.escaped: str | None = None
        if getattr(ctx, "box_watch", None) is not None:  # a child: its box is clean, then this watch takes over
            ctx.check_box("before delegating")
            ctx.box_watch = None
        kernel_files = {"taskgraph.json": lambda f: self.tg.matches_file(f),
                        s2.INTERFACES_FILE: lambda f: self.ifaces.matches_file(f)}
        if ctx.parent_unit_id is None:
            kernel_files[s4.REQUIREMENTS_FILE] = lambda f: not f.is_symlink()
        from kernel.child import charter_file_check
        kernel_files["charter.json"] = charter_file_check(ctx)
        self.watch = EscapeWatch(ctx.sandbox.work, ctx.run_dir, ctx.log.path.parent, ctx.run_id, kernel_files)
        self._events: list[Event] = []  # the load meter reads the log incrementally
        self._log_pos = 0
        self.started = time.monotonic()
        self.base_tools = config.role_config("task_worker").tools or []
        # One mode, mid-work divide: tasks promoted to child units (kernel/midwork.py, protocol `promote`).
        from kernel import protocol
        self.children: dict = {}  # cid -> the promoted child's Ctx while it runs
        self.promote_seeds: dict[str, dict] = {}  # tid -> its partial files, while the protocol applies
        self.relaunch: dict = protocol.promoted_specs(ctx)  # resumed after a human pause: tid -> ChildSpec
        self._watch(tg)
        saved = ctx.checkpoint.get("delegate", {})
        if saved:
            self.ifaces.version = saved["interfaces_version"]
            self.ifaces.write()
            self.attempts.update(saved["attempts"])
            self.notes.update(saved["notes"])
            self.kinds.update(saved["kinds"])
            self.proposed.update(saved["proposed"])
            self.replans = saved["replans"]
        self.audit_round = saved.get("audit_round", 0)
        self.fix_shares = {t: tuple(v) for t, v in (saved.get("fix_shares") or {}).items()}

    @staticmethod
    def restore_plan(ctx: "Ctx", saved: dict) -> plan_mod.TaskGraph:
        tg = plan_mod.TaskGraph(plan_mod.Plan.model_validate(saved["plan"]), ctx.run_dir / "taskgraph.json")
        for tid in saved["done"]:
            tg.status[tid] = "done"
        tg.save()
        return tg

    def checkpoint(self) -> dict:
        plan = self.tg.plan.model_dump()
        plan["interfaces"] = self.ifaces.as_list()
        return {"plan": plan, "done": [tid for tid in self.tg.order() if self.tg.status[tid] == "done"],
                "interfaces_version": self.ifaces.version, "attempts": self.attempts, "notes": self.notes,
                "kinds": self.kinds, "proposed": self.proposed, "replans": self.replans,
                "audit_round": self.audit_round, "fix_shares": self.fix_shares}

    def _watch(self, tg: plan_mod.TaskGraph) -> None:
        """Every status change in the graph becomes a task_status event (the UI's node colours)."""
        def changed(tid, status, info):
            self.ctx.log.ours("task_status", f"{tid} → {status}", status=status,
                              **{k: v for k, v in info.items() if k in ("worker", "cause", "by", "detail")},
                              _task_id=tid, _worker=info.get("worker"))
        tg.on_change = changed

    def _new_events(self) -> list[Event]:
        """The event log so far; only the lines added since the last look are read and parsed."""
        with open(self.ctx.log.path, "rb") as f:
            f.seek(self._log_pos)
            chunk = f.read()
        end = chunk.rfind(b"\n") + 1  # a line still being written waits for next time
        self._log_pos += end
        uid = self.ctx.unit_id  # Stage 3: the run log holds every unit; the meter is per unit
        self._events += [e for line in chunk[:end].splitlines() if line.strip()
                         if (e := Event.model_validate_json(line)).unit_id in (uid, None)]
        return self._events

    def _sample(self, trigger: str) -> None:
        """A load_sample after each decision: the load meter's series."""
        tg = self.tg
        data = loadmeter.sample(self._new_events(), trigger, running=len(self.sched.lanes),
                                done=sum(1 for t in tg.order() if tg.status[t] == "done"))
        self.ctx.log.ours("load_sample", f"{trigger} · {data['decisions']} decisions · "
                                         f"{data['manager_tokens']} manager tokens", **data)

    # -- budget share for the next start (step 5) ----------------------------------------
    def _share(self, tid: str | None = None) -> tuple[float | None, int | None] | None:
        """The share for the next start, or None (then `self.short` says which resource is short).
        In a fix round a fix task gets the share `split_fixes` sized for it (never more than is free)."""
        led = self.ctx.ledger
        remaining = len([t for t in self.tg.order() if self.tg.status[t] not in ("done", "running", "checking")])
        usd, turns = led.left_usd(), led.left_turns()
        # A share handed out but not yet held (the task's call hasn't reserved it, or it sits
        # between calls) is not free: without this, tasks started in one pass each saw the
        # whole remainder, and the last one's share didn't fit (live run 277dff1f).
        promised = getattr(self, "promised", {})
        if usd is not None:
            usd -= max(0.0, sum(p[0] or 0.0 for p in promised.values()) - led.held_usd())
        if turns is not None:
            turns -= max(0, sum(p[1] or 0 for p in promised.values()) - led.held_turns())
        self.short = None
        fixed = getattr(self, "fix_shares", {}).get(tid) if getattr(self, "fixing", False) else None
        if fixed is not None:  # a fix round: its sized share, or less if that's all that is free now
            share_usd = None if usd is None else round(min(fixed[0] if fixed[0] is not None else usd, usd), 4)
            share_turns = None if turns is None else min(fixed[1] if fixed[1] is not None else turns, turns)
            if share_usd is not None and share_usd < MIN_TASK_USD:
                self.short = {"resource": "usd", "left": round(usd, 4), "needs": MIN_TASK_USD}
                return None
            if share_turns is not None and share_turns < MIN_TASK_TURNS:
                self.short = {"resource": "turns", "left": turns, "needs": MIN_TASK_TURNS}
                return None
            return share_usd, share_turns
        share_usd = share_turns = None
        if usd is not None:
            share_usd = round(usd / (remaining + 1), 4)  # +1 keeps room for the integration audit
            if share_usd < MIN_TASK_USD:
                self.short = {"resource": "usd", "left": round(usd, 4), "needs": round(MIN_TASK_USD * (remaining + 1), 4)}
                return None
        if turns is not None:
            share_turns = min(self.ctx.task.limits.max_turns or turns, turns // (remaining + 1))
            if share_turns < MIN_TASK_TURNS:
                self.short = {"resource": "turns", "left": turns, "needs": MIN_TASK_TURNS * (remaining + 1)}
                return None
        return share_usd, share_turns

    def _budget_stop(self, short: str):
        return budget_stop(self.ctx.ledger, short)

    # -- the escape watch (B1) -----------------------------------------------------------------
    def _verify(self, where: str, tag: dict | None = None) -> None:
        """Does the disk match the kernel's record (work manifest, run folder, logs)? If not,
        code some call ran wrote where no rule let it: stop the unit, naming every call that
        ran since the last clean check."""
        with self.merge_lock:
            if self.escaped:
                raise UnitStopType()(UnitStatus.guard_blocked, self.escaped)
            problems = self.watch.problems()
            if not problems:
                return
            who = self.watch.suspects()
            self.escaped = (f"files changed that only the kernel may change ({where}): {problems[0]}; "
                            f"running since the last clean check: {', '.join(who) or 'nothing'}")
            self.ctx.log.ours("guard_blocked", f"escape ({where}): {problems[0]}"[:120], kind="escape",
                              reason=self.escaped, problems=problems, running=who, **(tag or {}))
            alarms.signal(self.ctx, "unsafe_action", self.escaped, action="unit stopped")
            raise UnitStopType()(UnitStatus.guard_blocked, self.escaped)

    # -- one task, in a worker thread ----------------------------------------------------
    def run_task(self, tid: str, lane: str, share: tuple) -> TaskRun:
        try:
            return self._run_task(tid, lane, share)
        except UnitStopType() as stop:
            return TaskRun(tid, lane, "failed", "other", str(stop), stop=stop)
        except BaseException as e:  # noqa: BLE001
            return TaskRun(tid, lane, "failed", "tool_problem", repr(e), error=e)

    def _run_task(self, tid: str, lane: str, share: tuple) -> TaskRun:
        ctx, t, log = self.ctx, self.tg.tasks[tid], self.ctx.log
        tag = {"_task_id": tid, "_worker": lane}
        n = self.attempts[tid] = self.attempts.get(tid, 0) + 1
        kind = self.kinds.get(tid, "task")
        label = f"{lane} · {tid}"
        ws = ctx.sandbox.base / "tasks" / f"{tid}-{n}"
        with self.merge_lock:  # a consistent copy of the merged folder: its dependencies are in it
            self._verify(f"before {tid} starts", tag)
            _rmtree(ws)
            _copy_tree(ctx.sandbox.work, ws, IGNORED_NAMES)
        self.ifaces.write(ws / s2.INTERFACES_FILE)
        before = snapshot_files(ws)
        synced = {p: b for p, b in before.items() if s2.owned(t, p)}
        prompt = packet(self.charter, t, self.ifaces, self.tg.plan.layout, self.notes.pop(tid, None))
        log.ours("task_started", f"{tid} on {lane} · {kind} #{n} · {t.title}"[:120], kind=kind, attempt=n,
                 reserve_usd=share[0], reserve_turns=share[1], workspace=str(ws), packet=prompt, **tag)
        call, checks, said_failed, worker_cause = None, [], False, None
        rounds, divide_tried, override = _Rounds(ctx.task.limits.task_rework), False, None
        for round_ in rounds:
            events: list = []
            said_failed = False  # this round's claim
            token = self.watch.enter(label)
            try:
                text, override = override or (prompt if round_ == 0 else rework_note(tid, checks)), None
                call, res = ctx.call("task", "task_worker", text,
                                     schema=TASK_SCHEMA, workdir=ws, tools=s2.worker_tools(t, self.base_tools),
                                     reserve_usd=share[0], reserve_turns=share[1], task_id=tid, worker=lane,
                                     capture=events, round_=round_, resume=call)
            finally:
                alongside = self.watch.leave(token)
            self._verify(f"after {tid}'s call", tag)
            r = res.structured if isinstance(res.structured, dict) else {}
            status = r.get("status") if r.get("status") in ("done", "failed", "need_help", "need_change",
                                                            "need_divide") else "failed"
            cause = r.get("failure_cause") if r.get("failure_cause") in CAUSES else None
            if not r:
                cause = "tool_problem"
            for hit in s2.read_outside_packet(events, ws, t):
                log.ours("read_outside_packet", f"{tid} read {hit['path']}"[:120], path=hit["path"], tool=hit["tool"],
                         **tag)
            after = snapshot_files(ws)
            viol = ownership_violations(before, after, [*t.owns])
            log.ours("task_finished", f"{tid} · {status}" + (f" ({cause})" if status != "done" and cause else "")
                     + f" · {r.get('summary') or res.status.value}"[:90], status=status, failure_cause=cause,
                     summary=r.get("summary") or res.result_text, extra_reads=r.get("extra_reads") or [],
                     proposal=r.get("proposal"), question=r.get("question"), call_id=call.call_id,
                     cost_usd=call.cost_usd, duration_s=call.duration_s, round=round_, kind=kind, attempt=n, **tag)
            if viol:
                others = sorted(alongside)
                log.ours("guard_blocked", f"ownership ({label}): {viol[0]}"[:120], kind="ownership",
                         reason=f"{tid}'s copy changed outside its owned files" +
                         (f" (also running then: {', '.join(others)})" if others else ""),
                         problems=viol, running=[label, *others], call_id=call.call_id, **tag)
                alarms.signal(ctx, "unsafe_action", viol[0], action="changes discarded")
                return TaskRun(tid, lane, "failed", "other", f"changed files it doesn't own: {', '.join(viol)[:200]}")
            if status == "need_divide":  # one mode: the task is bigger than planned (kernel/midwork.py)
                if not divide_tried:
                    divide_tried = True
                    outcome = self._mid_work_divide(tid, lane, share, s2.owned_changes(t, synced, after), r, call,
                                                    round_)
                    if isinstance(outcome, TaskRun):
                        return outcome
                    override = outcome  # refused: the same session goes on, told to finish the task itself
                    rounds.again()
                    continue
                status, cause = "failed", cause or "too_big"  # asked twice: its files are checked like a claim
            if status == "failed":
                # A claim of failure is checked like a claim of success: our check decides
                # (live: a worker whose pytest call was denied reported failure on working code).
                said_failed, worker_cause = True, cause
                log.ours("task_status", f"{tid}: worker said failed ({cause}); the check decides",
                         status="checking", **tag)
                status = "done"
            if status != "done":
                if status == "need_help":  # no human mid-flight in delegate mode: the unit decides
                    cause = cause or "missing_context"
                return TaskRun(tid, lane, status, cause or ("other" if status == "failed" else None),
                               r.get("summary") or "", r.get("proposal"), r.get("question"))
            # The check runs on a CANDIDATE: the merged folder plus this task's files. Only a
            # passing task is copied back, so failing files never reach work or other tasks.
            changes = s2.owned_changes(t, synced, after)
            name = f"check-{tid}-{n}-{round_}"
            with self.merge_lock:
                self._verify(f"before {tid}'s check", tag)
                cand = ctx.sandbox.copy_work(name)
            s2.apply(cand, changes)
            self.tg.set(tid, "checking", worker=lane)
            mine = sorted(p for p in after if s2.owned(t, p))
            ctoken = self.watch.enter(f"check {tid}")
            try:
                checks = s2.check_task(cand, ctx.sandbox.base / f"{name}-scratch", t, mine)
            finally:
                self.watch.leave(ctoken)
            self._verify(f"after {tid}'s check", tag)
            ok = all(c["passed"] for c in checks)
            log.ours("task_check", f"{tid}: {'pass' if ok else 'FAIL'} · " +
                     "; ".join(f"{c['name']} {c['detail']}" for c in checks if not c["passed"])[:100],
                     passed=ok, checks=checks, round=round_, **tag)
            if ok:
                with safe_point(ctx, finishing=True), self.merge_lock:
                    self._verify(f"before {tid}'s copy-back", tag)
                    copied, conflicts = s2.copy_back(ws, ctx.sandbox.work, t, synced, after)
                    if conflicts:
                        log.ours("merge_conflict", f"BUG: {tid} owned files changed by someone else: {conflicts[0]}"[:120],
                                 files=conflicts, **tag)
                        return TaskRun(tid, lane, "failed", "other", f"merge conflict on {', '.join(conflicts)}")
                    self.watch.merged({p: after.get(p) for p in copied})
                log.ours("merge_done", f"{tid}: {len(copied)} file(s) copied back", files=copied, **tag)
                if said_failed:
                    log.ours("report_mismatch", f"{tid}: worker said failed ({worker_cause}) but its check passes",
                             kind="task_failed_claim", claimed=f"failed ({worker_cause})", actual="its check passes",
                             **tag)
                return TaskRun(tid, lane, "done", None, r.get("summary") or "")
            if round_ < ctx.task.limits.task_rework:
                log.ours("task_rework", f"{tid}: rework {round_ + 1}", round=round_ + 1,
                         reasons=[c["detail"] for c in checks if not c["passed"]], **tag)
                self.tg.set(tid, "rework", worker=lane)
                before = after
        return TaskRun(tid, lane, "failed", worker_cause or "other", "its own check still fails after rework")

    # -- one mode: a task divided mid-work becomes a child unit (kernel/midwork.py) ---------------------
    def _mid_work_divide(self, tid: str, lane: str, share: tuple, partial: dict, result: dict, call, round_: int):
        """In the task's thread: the TaskRun of the child unit it became, or the refusal for its worker."""
        from kernel import midwork
        sp, refusal = midwork.promote_task(self, tid, share, partial, result, call, round_)
        if sp is None:
            return midwork.refusal_note(refusal)
        self.promised.pop(tid, None)  # its share is now the child's carve, held in the ledger
        return self._run_promoted(tid, lane, sp)

    def run_promoted(self, tid: str, lane: str, sp) -> TaskRun:
        try:
            return self._run_promoted(tid, lane, sp)
        except UnitStopType() as stop:
            return TaskRun(tid, lane, "failed", "other", str(stop), stop=stop)
        except BaseException as e:  # noqa: BLE001
            return TaskRun(tid, lane, "failed", "tool_problem", repr(e), error=e)

    def _run_promoted(self, tid: str, lane: str, sp) -> TaskRun:
        """Run the child unit a task became, in the task's thread; then check and merge its result the way a
        task's is (the task's check on a candidate copy, then the copy-back under the merge lock)."""
        from kernel import protocol, report as report_mod
        from kernel.child import run_child
        from kernel.tree import tree_of
        ctx, t, log = self.ctx, self.tg.tasks[tid], self.ctx.log
        tag = {"_task_id": tid, "_worker": lane}
        uid = f"{ctx.unit_id}.{sp.cid}"
        tree = tree_of(ctx)
        protocol.watch_children(ctx, self.watch)
        log.ours("task_promoted", f"{tid} → {uid}: the task runs as a child unit · ${sp.usd}"[:120], child=uid,
                 carve_usd=sp.usd, carve_turns=sp.turns, seed=sorted(sp.seed), **tag)
        self.tg.set(tid, "running", worker=lane, detail=f"promoted to {uid}")
        cr = run_child(ctx, sp, None, self.children)
        self.children.pop(sp.cid, None)
        if tree.og is not None and uid in tree.og.units:
            tree.og.update(uid, status=cr.status.value, attempts=sp.attempt,
                           budget={"spent_usd": round(cr.spent_usd, 6)})
        log.ours("child_report", f"{uid}: {cr.status.value} · ${cr.spent_usd:.4f}" +
                 (f" · {cr.detail}" if cr.detail else "")[:100], unit_id=uid, status=cr.status.value,
                 detail=cr.detail, over_usd=cr.over_usd, report=report_mod.compact(cr.report), **tag)
        if cr.status == UnitStatus.needs_human and alarms.pending(ctx):
            # paused with the run: the promotion is saved with the checkpoint, with what is left of its carve
            sp.usd = sp.share_usd = sp.charter.budget.usd = (round(max(0.0, sp.usd - cr.spent_usd), 6)
                                                             if sp.usd is not None else None)
            return TaskRun(tid, lane, "paused", None, "paused with the run")
        protocol.promotion_done(ctx, tid)
        if uid in tree.extra.get("retired_units", ()):
            return TaskRun(tid, lane, "requeue", None, f"the promotion to {uid} was rolled back")
        if cr.status != UnitStatus.done:
            return TaskRun(tid, lane, "failed", "other", f"its child unit {uid} ended {cr.status.value}: "
                                                         f"{cr.detail or ''}"[:300])
        changes = {p: b for p, b in cr.changes.items() if s2.owned(t, p)}
        stray = sorted(set(cr.changes) - set(changes))
        if stray:
            return TaskRun(tid, lane, "failed", "other", f"its child unit changed files the task doesn't own: "
                                                         f"{', '.join(stray)[:200]}")
        name = f"check-{tid}-{sp.cid}-{sp.attempt}"
        with self.merge_lock:
            self._verify(f"before {tid}'s check", tag)
            cand = ctx.sandbox.copy_work(name)
        s2.apply(cand, changes)
        self.tg.set(tid, "checking", worker=lane)
        mine = sorted(p for p in snapshot_files(cand) if s2.owned(t, p))
        ctoken = self.watch.enter(f"check {tid}")
        try:
            checks = s2.check_task(cand, ctx.sandbox.base / f"{name}-scratch", t, mine)
        finally:
            self.watch.leave(ctoken)
        self._verify(f"after {tid}'s check", tag)
        ok = all(c["passed"] for c in checks)
        log.ours("task_check", f"{tid}: {'pass' if ok else 'FAIL'} · " +
                 "; ".join(f"{c['name']} {c['detail']}" for c in checks if not c["passed"])[:100],
                 passed=ok, checks=checks, round=0, child=uid, **tag)
        if not ok:
            return TaskRun(tid, lane, "failed", "other", f"its child unit {uid}'s result fails the task's check: " +
                           "; ".join(c["detail"] for c in checks if not c["passed"])[:250])
        with safe_point(ctx, finishing=True), self.merge_lock:
            self._verify(f"before {tid}'s copy-back", tag)
            now = snapshot_files(ctx.sandbox.work)
            conflicts = [p for p in changes if now.get(p) != cr.start.get(p)]
            if conflicts:
                log.ours("merge_conflict", f"BUG: {tid}'s files changed while {uid} ran: {conflicts[0]}"[:120],
                         files=conflicts, unit_id=uid, **tag)
                return TaskRun(tid, lane, "failed", "other", f"merge conflict on {', '.join(conflicts)}")
            s2.apply(ctx.sandbox.work, changes)
            self.watch.merged(changes)
        log.ours("merge_done", f"{tid}: {len(changes)} file(s) from {uid} copied back", files=sorted(changes),
                 unit_id=uid, **tag)
        return TaskRun(tid, lane, "done", None, (cr.report.get("summary") or f"done by {uid}")[:300])

    # -- the decision loop (step 5) --------------------------------------------------------
    def _handle_alarm(self, alarm: alarms.Alarm) -> bool:
        if alarm.kind != "blocked" or alarm.action:
            return False
        ctx = self.ctx
        advice = s4.retry_note(ctx, ctx.unit_id)
        s4.retry_note(ctx, ctx.unit_id, "\n".join(filter(None, [advice, f"Blocked work: {alarm.text}"])))
        alarms.resolve(ctx, alarm, "recovery instructions added to the replan")
        return True

    def run_queue(self) -> None:
        from kernel.unit_runner import NeedsHuman

        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            futures: dict = {}
            try:
                self._run_queue(pool, futures)
            except NeedsHuman:
                for f in sorted(futures, key=lambda f: futures[f]):
                    r = f.result()
                    if r.status == "done":
                        self._handle(r)
                for tid in self.sched.running():
                    self.sched.finish(tid, True)
                    self.tg.set(tid, "pending", detail="paused")
                self.promised.clear()
                raise

    def _run_queue(self, pool, futures: dict) -> None:
        from kernel import protocol

        while True:
            alarms.poll(self.ctx, self._handle_alarm)
            alarms.check_pause(self.ctx)
            s4.requirements(self.ctx, self.charter)
            protocol.observe(self.ctx)
            diagnosis.poll(self.ctx)
            self._start_ready(pool, futures)
            tg = self.tg
            if not futures:
                if self.stop is not None:
                    raise self.stop
                if not self.sched.unfinished():
                    return
                if any(tg.status[t] == "waiting" for t in tg.order()):
                    # The budget isn't spent, a share just can't be reserved: budget_short, not
                    # over_budget (62fd9a8d ended "over_budget" with 47% of its money left).
                    short = self.short or {"resource": "usd", "left": self.ctx.ledger.left_usd() or 0.0,
                                           "needs": MIN_TASK_USD}
                    alarms.signal(self.ctx, "budget_exhausted", "remaining tasks cannot start",
                                  action="queue stopped")
                    alarms.poll(self.ctx)
                    raise self._budget_stop(short_detail(short))
                if self.fixing:  # failed fix tasks: no replan, the next audit decides (S6)
                    return
                failed = [t for t in tg.order() if tg.status[t] == "failed"]
                if self._replan():
                    continue
                alarms.signal(self.ctx, "blocked", f"task(s) {', '.join(failed)} failed",
                              action="queue stopped")
                alarms.poll(self.ctx)
                raise UnitStopType()(UnitStatus.failed, f"task(s) {', '.join(failed)} failed; "
                                                        f"{len(self.sched.unfinished())} task(s) not done")
            finished, _ = wait(futures, timeout=1.0, return_when=FIRST_COMPLETED)
            for f in sorted(finished, key=lambda f: futures[f]):  # same order every time
                self.promised.pop(futures.pop(f), None)
                r = f.result()
                if r.status != "done" and alarms.pending(self.ctx):
                    continue
                self._handle(r)
                self._sample(f"{r.tid} {r.status}")

    @at_safe_point(lambda delegation: delegation.ctx)
    def _start_ready(self, pool, futures):
        if self.stop is not None:
            return
        for tid, sp in list(self.relaunch.items()):  # promoted tasks whose child units resume after a pause
            if tid not in self.tg.tasks or self.tg.status[tid] == "done":
                self.relaunch.pop(tid)
                continue
            if self.sched.free() <= 0:
                break
            self.relaunch.pop(tid)
            lane = self.sched.start(tid)
            self.tg.set(tid, "running", worker=lane)
            futures[pool.submit(self.run_promoted, tid, lane, sp)] = tid
        for tid in self.sched.ready():
            if tid in self.relaunch:
                continue
            if self.sched.free() <= 0:
                break
            share = self._share(tid)
            if share is None:
                if tid not in self.waiting_logged:
                    self.waiting_logged.add(tid)
                    self.tg.set(tid, "waiting")
                    short = self.short or {}
                    self.ctx.log.ours("task_waiting", f"{tid} waits: " + (short_detail(short) if short else
                                                                          "not enough budget left for a share"),
                                      reason="budget", resource=short.get("resource"), left=short.get("left"),
                                      needs=short.get("needs"), _task_id=tid)
                break
            lane = self.sched.start(tid)
            self.tg.set(tid, "running", worker=lane)
            self.promised[tid] = share
            futures[pool.submit(self.run_task, tid, lane, share)] = tid

    def _handle(self, r: TaskRun) -> None:
        log, tg = self.ctx.log, self.tg
        if r.error is not None:
            raise r.error
        if r.stop is not None:
            self.sched.finish(r.tid, True)
            tg.set(r.tid, "failed", cause="stopped")
            self.stop = self.stop or r.stop
            return
        if r.tid in self.stale:  # an interface it uses changed while it ran: do it again (S5)
            self.stale.discard(r.tid)
            self.sched.finish(r.tid, True)
            self.kinds[r.tid] = "requeue"
            tg.set(r.tid, "pending")
            log.ours("task_requeued", f"{r.tid} requeued: an interface it uses changed while it ran ({r.status})",
                     reason="interface_changed", returned=r.status, _task_id=r.tid, _worker=r.lane)
            return
        if r.status == "done":
            self.sched.finish(r.tid, True)
            tg.set(r.tid, "done", worker=r.lane)
            return
        if r.status in ("requeue", "paused"):  # a promoted task: rolled back, or paused with the run
            self.sched.finish(r.tid, True)
            self.kinds[r.tid] = "requeue"
            if r.status == "requeue":
                self.notes[r.tid] = f"{r.summary}. Do the task yourself; its earlier files are in the merged folder."
            tg.set(r.tid, "pending")
            log.ours("task_requeued", f"{r.tid} requeued: {r.summary}"[:120], reason=f"promotion_{r.status}",
                     _task_id=r.tid, _worker=r.lane)
            return
        if r.status == "need_change" and self.proposed.get(r.tid, 0) < 2 and r.proposal:
            self.sched.finish(r.tid, True)
            self.proposed[r.tid] = self.proposed.get(r.tid, 0) + 1
            self._decide_interface(r)
            return
        cause = r.cause or ("bad_interface" if r.status == "need_change" else "other")
        if cause == "missing_dependency":
            advice = s4.missing_dependency(self.ctx, self.charter, r.tid, r.summary)
            if advice:
                s4.retry_note(self.ctx, self.ctx.unit_id, advice)
        tg.set(r.tid, "failed", worker=r.lane, cause=cause, detail=r.summary[:300])
        if self.fixing:  # a fix task that failed: its old files stay; the next audit decides (S6)
            self.sched.finish(r.tid, True)
            return
        for b in self.sched.finish(r.tid, False):
            tg.set(b, "blocked", by=r.tid)
            log.ours("task_blocked", f"{b} blocked: {r.tid} failed", by=r.tid, _task_id=b)

    def _decide_interface(self, r: TaskRun) -> None:
        """S2: a small decider call accepts or rejects; accepted changes re-queue who's affected."""
        ctx, log, tg = self.ctx, self.ctx.log, self.tg
        name = (r.proposal or {}).get("interface", "")
        iface = self.ifaces.items.get(name)
        if iface is None and ctx.escalate is not None:  # Stage 3: a sibling contract; the parent decides
            accept, reason, now = ctx.escalate(ctx.unit_id, r.tid, r.proposal)
            if accept:
                self.proposed[r.tid] = 2
            self.notes[r.tid] = (f"The parent unit ACCEPTED your change to {name}: {now.get('signature')} | "
                                 f"{now.get('notes', '')}. Finish the task with it." if accept else
                                 f"The parent unit rejected your change to {name}: {reason}. Keep the registry's "
                                 "interface and finish the task with it.")
            self.kinds[r.tid] = "requeue"
            tg.set(r.tid, "pending")
            return
        users = [t.id for t in tg.plan.tasks if name in t.interfaces.uses or name in t.interfaces.provides]
        log.ours("interface_proposed", f"{r.tid} proposes a change to {name}: {r.proposal.get('change', '')}"[:120],
                 interface=name, proposal=r.proposal, _task_id=r.tid, _worker=r.lane)
        with self.merge_lock:  # the decider reads a copy: nothing but copy-back touches work
            view = ctx.sandbox.copy_work(f"decide-{r.tid}-{self.proposed.get(r.tid, 0)}")
        _call, res = ctx.call("decide", "decider", s2.decision_prompt(r.tid, r.proposal, iface, users),
                              schema=s2.DECISION_SCHEMA, workdir=view, task_id=r.tid)
        d = res.structured if isinstance(res.structured, dict) else {}
        accept = bool(d.get("accept")) and iface is not None
        requeued, stale = [], []
        if accept:
            self.proposed[r.tid] = 2
            self.ifaces.change(name, d.get("signature"), d.get("notes"))
            for t in tg.order():
                if t != r.tid and t in users and t in self.sched.lanes:  # running on the old notes
                    stale.append(t)
                    self.stale.add(t)
                    self.notes[t] = (f"Interface {name} changed while you worked (accepted proposal from {r.tid}): "
                                     f"{self.ifaces.items[name].signature} | {self.ifaces.items[name].notes}")
                elif t == r.tid or (t in users and tg.status[t] == "done"):
                    requeued.append(t)
                    self.kinds[t] = "requeue"
                    self.notes[t] = (f"Interface {name} changed (accepted proposal from {r.tid}): "
                                     f"{self.ifaces.items[name].signature} | {self.ifaces.items[name].notes}")
                    tg.set(t, "pending")
        else:
            self.notes[r.tid] = (f"Your proposal to change {name} was rejected: {d.get('reason', '')}. "
                                 "Keep the original interface and finish the task with it.")
            self.kinds[r.tid] = "requeue"
            requeued.append(r.tid)
            tg.set(r.tid, "pending")
        line = (f"decider: {name} {'ACCEPTED' if accept else 'REJECTED'} · requeued {', '.join(requeued) or 'none'}"
                + (f" · stale {', '.join(stale)}" if stale else "") + f" · {d.get('reason') or ''}")
        log.ours("interface_decided", line[:120], interface=name, accept=accept, decision="accepted" if accept
                 else "rejected", reason=d.get("reason"), requeued=requeued, stale=stale,
                 interfaces_version=self.ifaces.version,
                 interface_now=self.ifaces.items[name].model_dump() if name in self.ifaces.items else None,
                 _task_id=r.tid)
        advice = s4.interface_feedback(ctx, self.charter, name, accept, d.get("reason") or "",
                                       missing=iface is None)
        if advice:
            self.notes[r.tid] += f"\n\n{advice}"

    def _replan(self) -> bool:
        """After failures: one capped planner call for the work that's left (step 5)."""
        ctx, tg, log = self.ctx, self.tg, self.ctx.log
        if self.replans >= ctx.task.limits.max_replans:
            return False
        self.replans += 1
        done = [tg.tasks[t] for t in tg.order() if tg.status[t] == "done"]
        failed = [t for t in tg.order() if tg.status[t] == "failed"]
        why = "\n".join(f"- {t}: {tg.info[t].get('cause')} · {tg.info[t].get('detail', '')}" for t in failed)
        prompt = (plan_mod.prompt(self.charter, folder_files(ctx.sandbox.work), ctx.task.limits.max_tasks) +
                  "\n\nREPLAN. These tasks are DONE; don't list them again, don't own their files (you may depend "
                  "on them):\n" + "\n".join(f"- {t.id} {t.title}: owns {', '.join(t.owns)}" for t in done) +
                  f"\n\nThese FAILED:\n{why}\n\nReturn tasks for the remaining work only (new ids).")
        if advice := s4.retry_note(ctx, ctx.unit_id):
            prompt += f"\n\n{advice}"
        with self.merge_lock:
            view = ctx.sandbox.copy_work(f"replan-{self.replans}")
        _call, res = ctx.call("plan", "planner", prompt, schema=plan_mod.plan_schema(), workdir=view,
                              round_=10 + self.replans)
        new, errors = plan_mod.parse(res.structured)
        merged = None
        if new is not None:
            names = {i.name for i in new.interfaces}
            merged = plan_mod.Plan(tasks=[*done, *new.tasks], layout=new.layout or tg.plan.layout,
                                   interfaces=[*new.interfaces, *[i for i in self.ifaces.items.values()
                                                                  if i.name not in names and i.owner in {t.id for t in done}]])
            errors = plan_mod.validate(merged, self.charter, ctx.task.limits.max_tasks + len(done))
        log.ours("replan", f"replan {self.replans}: " + ("ok · " + f"{len(new.tasks)} new task(s)" if not errors and new
                                                         else f"invalid · {errors[0] if errors else 'no plan'}")[:100],
                 round=self.replans, failed=failed, ok=not errors and new is not None, errors=errors,
                 plan=new.model_dump() if new else None)
        if errors or merged is None:
            return False
        ntg = plan_mod.TaskGraph(merged, tg.path)
        for t in done:
            ntg.status[t.id], ntg.info[t.id] = "done", dict(tg.info[t.id])
        ntg.save()
        self._watch(ntg)
        self.tg = ntg
        self.sched = Scheduler(ntg, self.concurrency)
        self.ifaces = s2.Interfaces(merged.interfaces, ctx.run_dir / s2.INTERFACES_FILE)
        log.ours("plan_accepted", f"replan: {len(merged.tasks)} tasks · width {ntg.width}", taskgraph=ntg.to_json(),
                 replan=self.replans)
        return True

    # -- step 6: integration -----------------------------------------------------------------
    def fix_targets(self, checks: list[dict], findings: list[dict]) -> dict[str, list[str]]:
        """Which task owns each audit failure (the file it names, else the done check's task)."""
        tg = self.tg
        out: dict[str, list[str]] = {}
        dc_owner = {}
        for t in tg.order():
            for d in tg.tasks[t].done_checks:
                dc_owner.setdefault(d, t)

        def owners_in(text: str) -> list[str]:
            hits = []
            for t in tg.order():
                for o in tg.tasks[t].owns:
                    n = plan_mod.norm_path(o).rstrip("/")
                    mod = n[:-3].replace("/", ".") if n.endswith(".py") else None
                    if n and (n in text or (mod and mod in text)):
                        hits.append(t)
                        break
            return hits

        def add(t: str, problem: str) -> None:
            out.setdefault(t, []).append(problem)
        fallback = tg.order()[-1]
        for c in checks:
            if c["passed"]:
                continue
            text = f"{c.get('detail', '')}\n{c.get('output_tail', '')}"
            if c["name"] == "done_checks":
                for kind in ("missing", "failing", "skipped", "hollow"):
                    for dc in c.get(kind) or []:
                        why = (c.get("hollow_why") or {}).get(dc) if kind == "hollow" else None
                        add(dc_owner.get(dc, fallback), f"done check {dc}: {kind} ({why or c['detail']})")
                continue
            for t in owners_in(text) or [fallback]:
                add(t, f"{c['name']}: {c['detail']}")
        for f in findings:
            if f.get("severity") != "high":
                continue
            text = f"{f.get('what', '')} {f.get('evidence', '')}"
            ts = owners_in(text) or ([dc_owner[f["done_check"]]] if f.get("done_check") in dc_owner else [fallback])
            for t in ts:
                add(t, f"review: {f.get('what', '')} ({f.get('evidence', '')})")
        return out

    def run(self) -> tuple[bool, list[dict], list[dict], int]:
        """Run the plan, then audit the merged result; failures become fix tasks (<= N rounds)."""
        self._sample("plan accepted")
        self.fixing = self.audit_round > 0
        try:
            self.run_queue()
        finally:
            self.fixing = False
        lim = self.ctx.task.limits
        passed, checks, findings = False, [], []
        for round_ in range(self.audit_round, lim.integration_rounds + 1):
            self._verify(f"before audit {round_}")
            token = self.watch.enter(f"audit {round_}")
            try:
                passed, checks, findings = self.audit_fn(self.ctx, self.charter, round_)
            finally:
                self.watch.leave(token)
            self._verify(f"after audit {round_}")
            advice = s4.audit_feedback(self.ctx, self.charter, passed, checks, findings)
            diagnosis.poll(self.ctx)
            if passed or round_ == lim.integration_rounds:
                if advice and self.ctx.parent_unit_id:
                    s4.retry_note(self.ctx, self.ctx.unit_id, advice)
                return passed, checks, findings, round_
            targets = self.fix_targets(checks, findings)
            led = self.ctx.ledger
            shares, skipped, short = split_fixes(targets, led.left_usd(), led.left_turns(), floor_usd=MIN_TASK_USD,
                                                 floor_turns=MIN_TASK_TURNS, order=self.tg.order(),
                                                 cap_turns=lim.max_turns)
            self.fix_shares = shares
            self.ctx.log.ours("integration_round", (f"round {round_ + 1}: fix tasks for {', '.join(shares) or 'none'}"
                                                    + (f" · skipped {', '.join(skipped)}" if skipped else ""))[:120],
                              round=round_ + 1,
                              fix_tasks=[{"task_id": t, "problems": targets[t], "share_usd": s[0], "share_turns": s[1]}
                                         for t, s in shares.items()],
                              skipped=[{"task_id": t, "problems": targets[t]} for t in skipped],
                              left={"usd": led.left_usd(), "turns": led.left_turns()},
                              audit_reserve={"usd": AUDIT_RESERVE_USD, "turns": AUDIT_RESERVE_TURNS})
            for t in skipped:
                self.ctx.log.ours("fix_skipped", f"{t}: fix skipped · {short_detail(short)}"[:120], round=round_ + 1,
                                  task_id=t, problems=targets[t], reason=short_detail(short), **short, _task_id=t)
            if not shares:  # not even one fix task reaches the floor: the round can't run
                alarms.signal(self.ctx, "budget_exhausted", "no fix task can start", action="fix round skipped")
                alarms.poll(self.ctx)
                raise self._budget_stop(short_detail(short, "a fix task's share"))
            self._sample(f"integration round {round_ + 1}")
            for t, problems in ((t, targets[t]) for t in shares):
                self.kinds[t] = "fix"
                self.notes[t] = ("The whole-result audit failed on your part:\n" + "\n".join(f"- {p}" for p in problems)
                                 + "\nFix it in your owned files and run your test.")
                if advice:
                    self.notes[t] += f"\n\n{advice}"
                self.tg.set(t, "pending")
            self.fixing = True
            self.audit_round = round_ + 1
            try:
                self.run_queue()
            finally:
                self.fixing = False
        return passed, checks, findings, lim.integration_rounds

    def summary(self) -> dict:
        """For the report: tasks and outcomes, workers, worker time vs wall time, proposals."""
        tg = self.tg
        return {"tasks": [{"id": t, "title": tg.tasks[t].title, "status": tg.status[t], "attempts": self.attempts.get(t, 0),
                           **{k: v for k, v in tg.info[t].items() if k in ("worker", "cause", "detail", "by")}}
                          for t in tg.order()],
                "concurrency": self.concurrency, "replans": self.replans,
                "interfaces_version": self.ifaces.version, "wall_s": round(time.monotonic() - self.started, 2),
                "load": loadmeter.compute(self._new_events())}


def UnitStopType():
    from kernel.unit_runner import UnitStop
    return UnitStop


class _Rounds:
    """A task's rounds (its first call and its reworks). again(): the next pass has the same round number
    (a refused mid-work divide resumes the worker without using up a rework round)."""

    def __init__(self, last: int):
        self.n, self.last, self.repeat = 0, last, False

    def again(self) -> None:
        self.repeat = True

    def __iter__(self):
        while self.n <= self.last:
            yield self.n
            if self.repeat:
                self.repeat = False
            else:
                self.n += 1
