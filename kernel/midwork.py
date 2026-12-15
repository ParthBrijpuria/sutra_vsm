"""One mode, design point 3 (docs/one_mode_plan.md): divide MID-WORK.

A worker (a work_myself unit) or a task worker (a hand_out unit) that finds its job clearly bigger than
planned ends its call with status "need_divide" and a `divide` object. The kernel treats that as one more
choice of the unit's agent: logged (unit_choice, when "mid_work"), checked against the SAME hard limits as a
choice at the start (kernel/choice.py), and, when accepted, applied as a Stage 5 protocol change
(kernel/protocol.py: checkpoint, apply, observe):

    work_myself unit   `restructure.split` of the unit, built from the evaluator on its current slice (the
                       activity model sees the files already written). The worker's partial files stay; at the
                       next audit boundary the unit becomes a parent (protocol.run_pending), its children start
                       from its work folder, and it integrates their results.
    hand_out task      `restructure.promote`: the task becomes the child unit <unit>.<task id, lower case> with
                       the task's owns and done checks, its money share as its carve and its partial files as
                       its seed. The task's own thread runs the child (kernel/delegate.py); the delegation sees
                       the task running until the child reports, then checks and merges the child's result as
                       the task's. A child that fails fails the task (the delegation's replan and fix rounds
                       go on as for any failed task); a rolled-back promotion re-queues the task.

A refusal (a hard limit, or the protocol) goes back to the same worker session with the reasons: it
finishes the job itself. One mid-work divide per unit (a work_myself worker) or per task attempt.

Events (besides the protocol's restructure_proposed / checked / applied and orggraph_version, op split or promote):
    unit_choice          when "mid_work", tool "divide", by <unit id> or "<unit id>/<task id>", parts (the worker's),
                         midwork {source: worker|task, task?, call_id, round}, evidence
    unit_choice_checked  when "mid_work", by as above, accepted, rules, refused, next proceed | fallback, parts
    task_promoted        (a task) the child unit it became, its carve
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kernel.delegate import Delegation
    from kernel.unit_runner import Ctx

DIVIDE_SCHEMA = {
    "type": "object",
    "description": "only with status need_divide: why the job is bigger than planned, and how it splits",
    "properties": {
        "reason": {"type": "string", "description": "1-3 lines: what you found that makes the job too big"},
        "parts": {"type": "array", "description": "optional: the parts you see, each with its own files",
                  "items": {"type": "object", "properties": {
                      "title": {"type": "string"},
                      "owns": {"type": "array", "items": {"type": "string"}},
                      "done_checks": {"type": "array", "items": {"type": "string"}}}}},
    },
}
MAX_DIVIDES = 1  # mid-work divides a work_myself unit may ask for (a refusal means: finish it yourself)
SUBMIT_TRIES = 5  # a change refused only because a unit was busy (a copy-back) is tried again at once


def _reason(result: dict) -> str:
    div = result.get("divide") if isinstance(result.get("divide"), dict) else {}
    return (div.get("reason") or result.get("summary") or "").strip() or "(no reason given)"


def _parts(result: dict) -> list[dict] | None:
    div = result.get("divide") if isinstance(result.get("divide"), dict) else {}
    parts = [p for p in div.get("parts") or [] if isinstance(p, dict)]
    return [{"title": str(p.get("title") or "")[:80], "owns": [str(o) for o in p.get("owns") or []],
             "done_checks": [str(d) for d in p.get("done_checks") or []]} for p in parts] or None


def _submit(ctx: "Ctx", plan) -> tuple[bool, str | None]:
    """The protocol change, now: the worker waits for the answer, so a change is never held for later."""
    from kernel import protocol
    for i in range(SUBMIT_TRIES):
        if protocol.submit(ctx, plan, defer=False):
            return True, None
        rule, detail = protocol.last_refusal(ctx) or ("refused", "")
        if not protocol._transient(rule, detail) or i == SUBMIT_TRIES - 1:
            return False, f"the safe change protocol refused it ({rule}: {detail})"
        time.sleep(0.2)
    return False, "the safe change protocol refused it"


def refusal_note(refusal: str) -> str:
    return (f"The kernel REFUSED your request to divide the job: {refusal}\n\nFinish the job yourself, in this "
            "session, with the files you already have: do what is left, run the tests, then report as before "
            "(status done only if they pass).")


# ---------------------------------------------------------------------------
# A work_myself unit's worker: split the unit
# ---------------------------------------------------------------------------

def _named_grouping(decision, parts: list[dict] | None) -> str | None:
    """The evaluator's grouping whose children best hold the worker's parts (by their files)."""
    from kernel.plan import covers
    if decision is None or not parts:
        return None
    best, score = None, 0
    for c in decision.candidates:
        if c["kind"] != "unfold" or not all(r["passed"] for r in c["rules"] if r.get("hard")):
            continue
        hits = sum(1 for p in parts if p["owns"] and any(all(any(covers(o, f) for o in ch.get("owns") or [])
                                                              for f in p["owns"]) for ch in c["children"]))
        if hits > score:
            best, score = c["name"], hits
    return best


def divide_unit(ctx: "Ctx", worker: dict, call, round_: int):
    """The worker of a work_myself unit asked to divide. None: accepted (the protocol's split is pending and
    runs at the unit's next audit boundary; the caller keeps the worker's result). Otherwise the resumed
    worker's (call, result) after a refusal."""
    from kernel import choice, mode as mode_mod, protocol, restructure as rs
    from kernel.child import parent_charter
    from kernel.unit_runner import _work
    done = int(ctx.checkpoint.get("mid_work_divides", 0))
    if done >= MAX_DIVIDES:
        return None  # it was told to finish the job itself: the audit decides
    ctx.checkpoint["mid_work_divides"] = done + 1
    charter = ctx.charter or parent_charter(ctx)
    reason, parts = _reason(worker), _parts(worker)
    size = ctx.task.size if ctx.depth == 0 else None
    base = mode_mod.choose("auto", size, charter.model_dump(), ctx.task.limits.delegate_min_checks)
    ev = choice.Evidence(base, None, "auto")
    ev.out_of_reach = choice.out_of_reach(ctx)
    out = {"tool": "divide", "reason": reason, "parts": parts,
           "midwork": {"source": "worker", "call_id": call.call_id, "round": round_}}
    choice._log_choice(ctx, ev, {}, "divide", reason, 1, ctx.unit_id, False, out, when="mid_work")
    # the same hard rules as a divide chosen at the start; the activity model runs only if they can pass
    titles = [{"title": p["title"]} for p in parts or []]
    verdict = choice.check_divide(ctx, charter, ev, {"parts": titles})
    picked = next((c["name"] for c in ev.decision.candidates if c.get("chosen")), None) if verdict.accepted else None
    if verdict.accepted and (named := _named_grouping(ev.decision, parts)) and named != picked:
        verdict = choice.check_divide(ctx, charter, ev, {"grouping": named, "parts": titles})
    plan = None
    if verdict.accepted:
        decision = verdict.payload
        decision.chosen = "unfold"
        try:
            og = protocol.ensure_graph(ctx)
            plan = protocol._evaluate_split(ctx, rs.split(og.to_json(), ctx.unit_id, reason=f"mid-work divide: "
                                                                                              f"{reason}"[:300]),
                                            decision)
        except (rs.PlanError, ValueError) as e:
            verdict = choice.Verdict(False, [*verdict.rules, choice._rule("a split plan", False, str(e)[:300])],
                                     parts=verdict.parts)
    choice._log_checked(ctx, "divide", verdict, 1, "proceed" if verdict.accepted else "fallback", when="mid_work")
    if verdict.accepted:
        ok, refusal = _submit(ctx, plan)
        if ok:
            return None
    else:
        refusal = verdict.refused or "refused"
    return _work(ctx, refusal_note(refusal), round_, call)


# ---------------------------------------------------------------------------
# A hand_out unit's task worker: promote the task to a child unit
# ---------------------------------------------------------------------------

def task_charter(ctx: "Ctx", d: "Delegation", t, uid: str):
    """The child charter of a promoted task, the way kernel/contracts.build_charters makes a child's: the
    task's goal (with the parent's goal as context), the task's done checks, the interfaces it provides
    and uses as contracts, its paths, and the S5 grounding (TASCOI) checked against the parent's words."""
    from kernel import charter as charter_mod
    from kernel.charter import Budget, Charter, DecisionRights, Sourced
    from kernel.plan import norm_path
    parent = d.charter
    dcs = {x.id: x for x in parent.done_checks}
    checks = [dcs[x] for x in t.done_checks if x in dcs]
    sources = [x.source_trace for x in checks]
    org = "the parent's org graph"  # kernel records: S5 checks their provenance separately (kernel/s5.py)
    contracts = []
    for name in t.interfaces.provides:
        if i := d.ifaces.items.get(name):
            contracts.append(Sourced(text=f"Provide {i.name} ({i.kind}) exactly: {i.signature}"
                                          + (f" | {i.notes}" if i.notes else ""), source_trace=org))
    for name in t.interfaces.uses:
        if i := d.ifaces.items.get(name):
            contracts.append(Sourced(text=f"Use {i.name} ({i.kind}) from task {i.owner} exactly as written: "
                                          f"{i.signature}" + (f" | {i.notes}" if i.notes else ""), source_trace=org))
    test = norm_path(t.check.test_file)
    constraints = [*parent.constraints, *contracts,
                   Sourced(text=f"Create or change only these paths: {', '.join(t.owns)}.", source_trace=org),
                   Sourced(text=f"The parent checks your result with {test} ({t.check.what}): it must exist, "
                                "exercise your real code and pass.", source_trace=org)]
    if t.reads:
        constraints.append(Sourced(text=f"Read, never change: {', '.join(t.reads)}.", source_trace=org))
    goal = (f"YOUR PART of a larger job (task {t.id}, {t.title}; other workers build the other parts at the same "
            f"time): {t.goal}\n\nTHE WHOLE JOB, for context only (the user's words):\n{parent.goal}")
    ch = Charter(goal=goal, clarifications=list(parent.clarifications),
                 transformation=f"{t.title}: {t.goal}", customer=parent.customer, done_checks=checks,
                 constraints=constraints, out_of_scope=[f"anything outside {', '.join(t.owns)}", "the other tasks"],
                 budget=Budget(max_rework=parent.budget.max_rework),
                 decision_rights=DecisionRights(
                     may_decide=["the internal design of your own files"],
                     must_ask=["interface_changes", "any change to a shared interface"],
                     never=[*DecisionRights(may_decide=[], must_ask=[]).never, "change files outside your paths"]),
                 open_questions=[])
    ch = charter_mod.with_tascoi(ch, unit_id=uid, owner=ctx.unit_id, sources=sources, suppliers=[],
                                 source_texts=[parent.goal, *parent.clarifications])
    return ch, sources


def promote_task(d: "Delegation", tid: str, share: tuple, partial: dict, result: dict, call, round_: int):
    """A task worker asked to divide its task. (ChildSpec, None) when the protocol promoted it; else
    (None, the refusal for the worker)."""
    from kernel import choice, protocol, restructure as rs
    from kernel.child import ChildSpec
    ctx, t = d.ctx, d.tg.tasks[tid]
    by = f"{ctx.unit_id}/{tid}"
    cid = tid.lower()
    uid = f"{ctx.unit_id}.{cid}"
    reason, parts = _reason(result), _parts(result)
    usd, turns = share
    left = ctx.ledger.left_usd()
    if usd is not None and left is not None:
        usd = round(min(usd, max(0.0, left)), 6)
    out = {"tool": "divide", "reason": reason, "parts": parts,
           "midwork": {"source": "task", "task": tid, "call_id": call.call_id, "round": round_}}
    evidence = {"inputs": {"task": tid, "title": t.title, "owns": list(t.owns), "done_checks": list(t.done_checks),
                           "share_usd": share[0], "share_turns": share[1], "carve_usd": usd,
                           "partial_files": sorted(partial)},
                "candidates": [], "out_of_reach": choice.out_of_reach(ctx), "rule_of_thumb": None}
    choice._log_choice(ctx, None, {}, "divide", reason, 1, by, False, out, when="mid_work", evidence=evidence)
    try:
        charter, sources = task_charter(ctx, d, t, uid)
        charter.budget.usd, charter.budget.turns = usd, turns
        sp = ChildSpec(cid, charter, list(t.owns), usd, turns, title=t.title, sources=sources, seed=dict(partial),
                       share_usd=usd)
        verdict = choice.check_promote(ctx, sp, tid)
    except ValueError as e:
        sp, verdict = None, choice.Verdict(False, [choice._rule("a grounded child charter", False, str(e)[:300])],
                                           tasks=1)
    plan = None
    if verdict.accepted:
        try:
            # The graph's first write and its claim as a kernel file happen under the lock the escape
            # watch checks with, so a sibling task's check never sees orggraph.json as unclaimed.
            with d.merge_lock:
                og = protocol.ensure_graph(ctx, owns=[o for task in d.tg.tasks.values() for o in task.owns])
                protocol.watch_children(ctx, d.watch)
            plan = rs.promote(og.to_json(), ctx.unit_id, tid, title=t.title, owns=list(t.owns),
                              done_checks=list(t.done_checks), budget_usd=usd, turns=turns,
                              charter=charter.model_dump(), sources=sources, seed_files=sorted(partial),
                              reason=f"mid-work divide of task {tid}: {reason}"[:300])
        except rs.PlanError as e:
            verdict = choice.Verdict(False, [*verdict.rules, choice._rule("a promote plan", False, str(e)[:300])],
                                     parts=verdict.parts, tasks=1)
    choice._log_checked(ctx, "divide", verdict, 1, "proceed" if verdict.accepted else "fallback",
                        when="mid_work", by=by)
    if not verdict.accepted:
        return None, verdict.refused or "refused"
    protocol.watch_children(ctx, d.watch)  # the child's folder and the run-wide records are the kernel's
    d.promote_seeds[tid] = dict(partial)
    try:
        ok, refusal = _submit(ctx, plan)
    finally:
        d.promote_seeds.pop(tid, None)
    if not ok:
        return None, refusal
    return protocol.promoted_specs(ctx)[tid], None
