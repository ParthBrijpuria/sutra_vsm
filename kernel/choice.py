"""One mode (docs/one_mode_plan.md): every unit's agent chooses its own tool; the kernel guards.

    evidence (S3, code)   the Stage 2 size numbers (kernel/mode.py `choose`); for a job that isn't tiny,
                          the activity model, drivers and the evaluator (org.decide_structure, log=False):
                          candidates, net benefit, coupling, projected decisions vs the breaking point
    choose (S3, agent)    ONE structured call, role `chooser` (roles/chooser.md):
                          {tool, reason, grouping?, parts?, question?, alarm?}
    check (S5, code)      the choice against the HARD limits only (rules marked hard in mode.evaluate,
                          the run tree's depth/units/live caps, the functions table, a valid plan with
                          parallel parts). Soft evaluator rules are advice: shown and logged, never binding.
    re-choice             a refusal goes back to the agent (its session resumed) with the reasons;
                          at most MAX_ATTEMPTS choices, then work_myself as the kernel's decision.

Tools (old mode names in brackets, still written in work_mode_chosen / unfold_decision):
    work_myself [execute]   one worker does the job. Always allowed.
    hand_out [delegate]     the planner makes the tasks; needs a valid plan with >= 2 parallel parts.
    divide [unfold]         child units, each a full unit with the same tools. Code builds them from the
                            evaluator's best grouping that passes every hard rule (the agent may name one).
    ask_for_help            the question goes to the human (the run pauses as needs_human). The answer
                            comes back as a clarification and the unit chooses again.
    raise_alarm             alarms.signal(type, why), routed by the functions table. unsafe_action stops the
                            unit (guard_blocked, as from a worker); an alarm that reaches the human pauses
                            the run; any other alarm is recorded and the unit chooses again.

Forced (the hidden debug flag `--mode`, options["mode"]): no choose call. The forced tool is logged with
forced: true and still checked; a refused forced tool falls back as before: the kernel's rule picks the
next tool (by: "kernel"), and work_myself always passes.

Events (exactly the contract in docs/one_mode_plan.md, plus a few extra keys):
    unit_choice          s "S3": unit_id, tool, reason, when "start", attempt, by, forced, parts, tasks,
                         grouping, evidence {inputs, candidates, out_of_reach, rule_of_thumb}
    unit_choice_checked  s "S5": unit_id, tool, accepted, attempt, rules [{rule, passed, detail, hard}],
                         refused (str | None), next (proceed | re_choose | fallback), parts, tasks
A kernel fallback after the last refusal is one more unit_choice (by "kernel", attempt MAX_ATTEMPTS + 1,
fallback: true) and its unit_choice_checked (accepted, next "proceed").

Mid-work (kernel/midwork.py): a worker or task worker that ends with status need_divide is one more choice,
logged with when "mid_work" (by the unit, or "<unit>/<task>" for a task) and checked here with the same
hard rules (`check_divide` for a unit's own work, `check_promote` for one task becoming a child unit).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from kernel import alarms, delegate, mode as mode_mod

if TYPE_CHECKING:
    from kernel.charter import Charter
    from kernel.unit_runner import Ctx

TOOLS = ("work_myself", "hand_out", "divide", "ask_for_help", "raise_alarm")
OLD_NAME = {"work_myself": "execute", "hand_out": "delegate", "divide": "unfold"}
FORCED = {old: tool for tool, old in OLD_NAME.items()}  # the hidden --mode flag
MAX_ATTEMPTS = 3  # the first choice and at most 2 re-choices
RULE_OF_THUMB = "RULE OF THUMB: "  # a prompt line: "RULE OF THUMB: <tool> -- <why>" (the fake chooser reads it)

SCHEMA = {
    "title": "choose",
    "type": "object",
    "properties": {
        "tool": {"type": "string", "enum": list(TOOLS)},
        "reason": {"type": "string", "description": "1-3 lines: why this tool, from the evidence"},
        "grouping": {"type": "string", "description": "only with divide: the name of the evaluator's grouping "
                                                      "to use (e.g. 'unfold 2 (by area)'); empty = the best one"},
        "parts": {"type": "array", "description": "only with divide: a short title per part, in the grouping's "
                                                  "order (code builds the children)",
                  "items": {"type": "object", "properties": {"title": {"type": "string"},
                                                             "activities": {"type": "array",
                                                                            "items": {"type": "string"}}}}},
        "question": {"type": "string", "description": "only with ask_for_help: the one decision you need"},
        "alarm": alarms.SCHEMA,
    },
    "required": ["tool", "reason"],
}


def _rule(rule: str, passed: bool, detail: str, hard: bool = True) -> dict:
    return {"rule": rule, "passed": bool(passed), "detail": detail, "hard": hard}


# ---------------------------------------------------------------------------
# The evidence (S3, code)
# ---------------------------------------------------------------------------

@dataclass
class Evidence:
    base: mode_mod.Choice  # the Stage 2 size rule (execute, or a candidate)
    decision: mode_mod.Decision | None  # the evaluator (trivial for a small job); None: the unit may not divide
    requested: str  # auto, or the forced old mode name
    out_of_reach: list[str] = field(default_factory=list)  # hard limits the unit already can't pass
    plan: tuple | None = None  # (TaskGraph | None, problem | None) once planned
    evidence_only: bool = False  # modelled for the agent's evidence only: the size rule still says small

    @property
    def modelled(self) -> bool:
        return self.decision is not None and bool(self.decision.inputs.get("activity_model"))

    def inputs(self) -> dict:
        return {**self.base.inputs, **(self.decision.inputs if self.decision is not None else {})}

    def candidates(self) -> list[dict]:
        out = []
        for c in (self.decision.candidates if self.decision is not None else []):
            rules = [_rule(r["rule"], r["passed"], r.get("detail", ""), bool(r.get("hard"))
                           or c["kind"] == "execute") for r in c.get("rules", [])]
            out.append({"kind": c["kind"], "tool": FORCED.get(c["kind"]), "name": c["name"], "net": c.get("net"),
                        "passed": all(r["passed"] for r in rules),
                        "hard_passed": all(r["passed"] for r in rules if r["hard"]), "rules": rules,
                        "terms": c.get("terms") or {}, "coupling_ratio": c.get("coupling_ratio"),
                        "children": [{k: ch.get(k) for k in ("cid", "title", "activities", "owns", "done_checks",
                                                             "budget_usd")} for ch in c.get("children") or []]})
        return out

    def as_event(self, refused: dict) -> dict:
        tool, why = rule_of_thumb(self, refused)
        return {"inputs": self.inputs(), "candidates": self.candidates(), "out_of_reach": self.out_of_reach,
                "rule_of_thumb": {"tool": tool, "reason": why}}


def gather(ctx: "Ctx", charter: "Charter", requested: str) -> Evidence:
    """The Stage 2 numbers, and (for a job that isn't tiny, in a unit that may divide) the activity
    model, drivers and evaluator. The planner prefetch starts here, so a hand_out finds its plan ready."""
    size = ctx.task.size if ctx.depth == 0 else None  # a child is sized by its own charter, not the task's
    base = mode_mod.choose(requested, size, charter.model_dump(), ctx.task.limits.delegate_min_checks)
    decision, evidence_only = None, False
    if ctx.may_unfold:
        from kernel import org
        probe = base
        if not base.candidate and requested == "auto" and \
                len(charter.done_checks) >= ctx.task.limits.delegate_min_checks:
            # Found live (4c54ba5d): a 14-check calendar app named no files, so the size rule called it small
            # and the agent chose without the activity model or the evaluator's numbers. Many done checks
            # alone don't make a job big (the rule stays), but the agent sees the evidence before it chooses.
            probe = mode_mod.Choice("candidate", f"{base.reason}; modelled as evidence for the agent", requested,
                                    base.inputs)
            evidence_only = True
        decision = org.decide_structure(ctx, charter, probe, log=False, prefetch=not evidence_only)
    ev = Evidence(base, decision, requested, evidence_only=evidence_only)
    ev.out_of_reach = out_of_reach(ctx)
    return ev


def out_of_reach(ctx: "Ctx") -> list[str]:
    """Hard limits on divide the unit already can't pass, stated up front."""
    from kernel.functions import table_of
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    cfg = {"min_child_usd": 0.5, "parent_reserve": 0.25, **mode_mod.unfold_config()}
    out = []
    if not ctx.may_unfold:
        out.append(f"divide: depth limit (this unit is at depth {ctx.depth}; max depth {tree.max_depth})")
    if tree.units_left() < 2:
        out.append(f"divide: {tree.units_left()} unit(s) left in the run (max {tree.cfg['max_units']})")
    live_max = int(tree.cfg["max_live_units"])
    if len(tree.live) + 2 > live_max:
        out.append(f"divide: {len(tree.live)} units running now (max {live_max})")
    left = ctx.ledger.left_usd()
    if left is not None and left * (1 - cfg["parent_reserve"]) / 2 < cfg["min_child_usd"]:
        out.append(f"divide: ${left:.2f} left gives ${left * (1 - cfg['parent_reserve']) / 2:.2f} per child for 2 "
                   f"children (min ${cfg['min_child_usd']})")
    if table_of(ctx).right(ctx.unit_id, "creating_children") != "decide":
        out.append("divide: the functions table gives this unit no right to create children")
    return out


def rule_of_thumb(ev: Evidence, refused: dict) -> tuple[str, str]:
    """What the old fixed rule would pick, among tools not refused yet. Advice for the agent (and the
    default fake chooser's answer, so the scenario tests behave as before)."""
    d = ev.decision
    if ev.evidence_only:  # the old rule called it small: work_myself (unless that was refused, below)
        if refused:
            return "work_myself", "the other tools were refused; work_myself always passes"
        return "work_myself", ev.base.reason
    if ev.modelled:
        pool = [c for c in d.candidates if all(r["passed"] for r in c["rules"])
                and FORCED[c["kind"]] not in refused]
        if pool:
            best = mode_mod.pick(pool, "auto")
            return FORCED[best["kind"]], (d.reason if best is d.best else f"{best['name']} passes all its rules, "
                                                                              f"net {best['net']:+.2f}")
    elif d is not None and d.chosen == "delegate" and "hand_out" not in refused:
        return "hand_out", d.reason  # no usable activity model: the planner decides
    elif ev.base.candidate and "hand_out" not in refused and (d is None or not ev.modelled):
        return "hand_out", ev.base.reason + ": the planner decides if it has parallel parts"
    if refused:
        return "work_myself", "the other tools were refused; work_myself always passes"
    return "work_myself", ev.base.reason


# ---------------------------------------------------------------------------
# The choose call (S3, agent)
# ---------------------------------------------------------------------------

def _fmt_rules(rules: list[dict]) -> list[str]:
    return [f"      [{'HARD' if r['hard'] else 'advice'}] {r['rule']}: {'pass' if r['passed'] else 'FAIL'} "
            f"({r['detail']})" for r in rules]


def prompt(ctx: "Ctx", charter: "Charter", ev: Evidence) -> str:
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    cfg = mode_mod.unfold_config()
    inp = ev.inputs()
    lines = [
        "Choose how YOUR unit does its job. You are one unit of a viable system; you may work yourself, hand the "
        "work out as parallel tasks, divide it into child units, ask the human, or raise an alarm.",
        "",
        "THE JOB (your charter):",
        f"  {charter.transformation}",
        *[f"  {d.id}: {d.test_idea}" for d in charter.done_checks],
    ]
    if charter.clarifications:
        lines += ["", "THE HUMAN'S ANSWERS SO FAR:", *[f"  - {c}" for c in charter.clarifications]]
    left = ctx.ledger.left_usd()
    lines += [
        "",
        "WHERE YOU ARE:",
        f"  unit {ctx.unit_id}, depth {ctx.depth} of max {tree.max_depth}; "
        f"{'$%.2f' % left if left is not None else 'no money limit'} and "
        f"{ctx.ledger.left_turns() if ctx.ledger.left_turns() is not None else 'unlimited'} turns left; "
        f"{tree.units_left()} more units may be made in this run",
        "",
        "THE EVIDENCE (computed by the kernel):",
        f"  size: task size {inp.get('size') or 'unknown'}; {inp.get('done_checks')} done checks "
        f"(a big job has >= {inp.get('min_checks')}); {len(inp.get('files_named') or [])} files named "
        f"{inp.get('files_named') or ''} (a big job names >= {inp.get('min_files')})",
    ]
    if ev.modelled:
        lines += [
            f"  activity model: {inp['activities']} activities, ~{inp['est_tasks']} tasks of work, activity graph "
            f"width {inp['activity_width']} (parts that can run side by side)",
            f"  if you hand out, you coordinate every task: ~{inp['projected_delegate_decisions']:g} decisions "
            f"(breaking point {inp['breaking_decisions']}) and ~{inp['projected_delegate_context']} context tokens "
            f"(breaking point {inp['breaking_context']}) -> "
            f"{'ABOVE the breaking point' if inp['overloaded_as_delegate'] else 'below the breaking point'}",
            "  candidates (net = the evaluator's benefit score, higher is better):",
        ]
        for c in ev.candidates():
            head = f"    {c['tool']} \"{c['name']}\": net {c['net']:+.2f}"
            if c["kind"] == "unfold":
                head += f", coupling {c['coupling_ratio']} (max {cfg.get('max_coupling')})"
                head += "" if c["hard_passed"] else " -- FAILS A HARD RULE: can't be used"
            lines.append(head)
            for ch in c["children"]:
                lines.append(f"      {ch['cid']} {ch['title']}: owns {', '.join(ch['owns'] or [])}; done checks "
                             f"{', '.join(ch['done_checks'] or []) or 'none'}; ${ch['budget_usd']}")
            lines += _fmt_rules(c["rules"])
    elif ev.decision is not None and ev.decision.chosen == "delegate":
        lines.append(f"  no activity model: {ev.decision.reason}")
    else:
        lines.append(f"  no activity model was needed: {ev.base.reason}")
    lines += ["", "HARD LIMITS ALREADY OUT OF REACH:", *([f"  - {o}" for o in ev.out_of_reach] or ["  none"])]
    lines += [
        "",
        "RULES:",
        "  - work_myself is always allowed.",
        "  - Small jobs should usually be done by the unit itself: every split costs planning, coordination "
        "and integration.",
        "  - hand_out: a planner makes the tasks; the kernel refuses it without a valid plan of at least 2 tasks "
        "that can run in parallel.",
        "  - divide: code builds child units from one of the evaluator's groupings (name it in `grouping`, or leave "
        "it empty for the best). Each child is a full unit with the same tools. Only a grouping that passes every "
        "HARD rule can be used.",
        "  - [advice] rules are not binding: weigh them. [HARD] rules are limits the kernel enforces.",
        "  - ask_for_help only for a decision only the human can make (put it in `question`).",
        "  - raise_alarm (`alarm`: {type, why}) when an action would be unsafe, the goal looks wrong, you are "
        "blocked, or the budget can't do the job.",
        "",
        "Answer with `tool` and `reason`.",
    ]
    return "\n".join(lines)


def _rule_line(ev: Evidence, refused: dict) -> str:
    tool, why = rule_of_thumb(ev, refused)
    return f"{RULE_OF_THUMB}{tool} -- {why}"


def rechoice_prompt(tool: str, verdict: dict, refused: dict, ev: Evidence, left: int, note: str | None = None) -> str:
    if note is not None:
        head = [note]
    else:
        head = [f"The kernel REFUSED {tool}. Hard limits it breaks:",
                *[f"  - {r['rule']}: {r['detail']}" for r in verdict["rules"] if r["hard"] and not r["passed"]]]
    return "\n".join([*head, "",
                      f"Refused so far: {', '.join(refused) or 'none'} (the same choice will be refused again).",
                      f"Choose again ({left} choice(s) left; then the kernel does the work itself with one worker).",
                      _rule_line(ev, refused)])


def _ask(ctx: "Ctx", text: str, attempt: int, resume) -> tuple:
    """One choose call; a re-choice resumes the chooser's own session."""
    call, res = ctx.call("choose", "chooser", text, schema=SCHEMA, workdir=ctx.sandbox.work,
                         round_=attempt - 1, resume=resume)
    out = res.structured if isinstance(res.structured, dict) else {}
    return call, out


# ---------------------------------------------------------------------------
# The kernel's check (S5, code): hard limits only
# ---------------------------------------------------------------------------

@dataclass
class Verdict:
    accepted: bool
    rules: list[dict]
    payload: object = None  # hand_out: (TaskGraph, Choice); divide: the Decision for org.Unfolding
    parts: list | None = None
    tasks: int | None = None

    @property
    def refused(self) -> str | None:
        if self.accepted:
            return None
        return "; ".join(f"{r['rule']}: {r['detail']}" for r in self.rules if r["hard"] and not r["passed"])


def _rights(ctx: "Ctx") -> list[dict]:
    from kernel.functions import allocation_allowed
    ok = allocation_allowed(ctx, "budget_allocation", ctx.unit_id)
    return [_rule("right to allocate budget", ok, "functions table: budget_allocation " +
                  ("allowed" if ok else "not allowed for this unit"))]


def _plan(ctx: "Ctx", charter: "Charter") -> tuple:
    """The plan for hand_out: the prefetched one if it ran (accepted only now), else one planner call.
    Mirrors delegate.decide."""
    fut, ctx.plan_prefetch = ctx.plan_prefetch, None
    try:
        tg, problem = fut.result() if fut is not None else delegate.make_plan(ctx, charter)
        if fut is not None and tg is not None:
            delegate._accept(ctx, tg)
    except Exception as e:  # noqa: BLE001  a speculative plan that failed: plan now, as before
        from kernel.unit_runner import UnitStop
        if fut is None or (isinstance(e, UnitStop) and ctx.cancel.is_set()):
            raise
        tg, problem = delegate.make_plan(ctx, charter)
    return tg, problem


def check_hand_out(ctx: "Ctx", charter: "Charter", ev: Evidence) -> Verdict:
    rules = _rights(ctx)
    if not rules[0]["passed"]:
        return Verdict(False, rules)
    if ev.plan is None:  # one plan per choice: a second hand_out is judged on the same plan
        ev.plan = _plan(ctx, charter)
    tg, problem = ev.plan
    width = tg.width if tg is not None else 0
    rules += [_rule("a valid plan", tg is not None, f"no valid plan ({problem or 'invalid'})" if tg is None
                    else f"{len(tg.plan.tasks)} tasks, valid"),
              _rule("parallel parts", width >= 2, f"the planner found no parallel parts (width {width}): nothing to "
                                                  f"hand out in parallel" if width < 2 else f"plan width {width}")]
    final = mode_mod.after_plan(mode_mod.Choice("candidate", "hand_out", "auto", ev.inputs()), tg is not None,
                                width, problem)
    ok = all(r["passed"] for r in rules)
    return Verdict(ok, rules, (tg, final) if ok else None, tasks=len(tg.plan.tasks) if tg is not None else None)


def _ensure_model(ctx: "Ctx", charter: "Charter", ev: Evidence) -> None:
    """divide needs the evaluator's groupings: model a job the size rule called small, now (no prefetch)."""
    if ev.modelled or not ctx.may_unfold:
        return
    from kernel import org
    base = mode_mod.Choice("candidate", f"{ev.base.reason}; divide was chosen", "auto", ev.base.inputs)
    d = org.decide_structure(ctx, charter, base, log=False, prefetch=False)
    if d.inputs.get("activity_model"):
        ev.decision = d


def _child_rights(ctx: "Ctx") -> list[dict]:
    """The hard rules every way of making a child starts with: the depth limit and the functions table."""
    from kernel.functions import table_of
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    right = table_of(ctx).right(ctx.unit_id, "creating_children")
    return [_rule("depth: may divide", ctx.may_unfold, f"depth {ctx.depth}, max depth {tree.max_depth}" +
                  ("" if ctx.may_unfold else ": a unit at the depth limit can't create children")),
            _rule("right to create children", right == "decide", f"functions table: creating_children = {right}"),
            *_rights(ctx)]


def check_divide(ctx: "Ctx", charter: "Charter", ev: Evidence, out: dict) -> Verdict:
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    rules = _child_rights(ctx)
    if not all(r["passed"] for r in rules):
        return Verdict(False, rules)
    _ensure_model(ctx, charter, ev)
    if not ev.modelled:
        why = ev.decision.reason if ev.decision is not None else "no activity model"
        return Verdict(False, rules + [_rule("an activity model to divide", False, why)])
    unfolds = [c for c in ev.decision.candidates if c["kind"] == "unfold"]
    if not unfolds:
        return Verdict(False, rules + [_rule("a grouping into parts", False, "the evaluator found no way to split "
                                                                            "this job into 2 or more parts")])

    def hard_ok(c):
        return all(r["passed"] for r in c["rules"] if r.get("hard"))
    named = (out.get("grouping") or "").strip().lower()
    pick = next((c for c in unfolds if named and c["name"].lower() == named), None)
    if pick is None and out.get("parts"):  # the agent's parts named by their activities
        want = sorted(sorted(p.get("activities") or []) for p in out["parts"] if isinstance(p, dict))
        pick = next((c for c in unfolds if sorted(sorted(ch["activities"]) for ch in c["children"]) == want), None)
    if pick is None:
        passing = [c for c in unfolds if hard_ok(c)]
        pick = max(passing or unfolds, key=lambda c: (round(c["net"], 6), -len(c["children"])))
        note = (f"{named!r} is not one of the groupings; " if named else "") + f"using {pick['name']}"
    else:
        note = f"the agent named {pick['name']}"
    rules.append(_rule("grouping", True, note, hard=False))
    rules += [_rule(r["rule"], r["passed"], r.get("detail", ""), bool(r.get("hard"))) for r in pick["rules"]]
    k = len(pick["children"])
    live_max = int(tree.cfg["max_live_units"])
    rules.append(_rule("live units", len(tree.live) + k <= live_max,
                       f"{len(tree.live)} running + {k} new (max {live_max})"))
    ok = all(r["passed"] for r in rules if r["hard"])
    parts = [{x: ch.get(x) for x in ("cid", "title", "activities", "owns", "done_checks", "budget_usd")}
             for ch in pick["children"]]
    if not ok:
        return Verdict(False, rules, parts=parts)
    titles = [p.get("title") for p in out.get("parts") or [] if isinstance(p, dict)]
    if len(titles) == k and all(isinstance(t, str) and t.strip() for t in titles):
        for ch, t, p in zip(pick["children"], titles, parts):
            ch["title"] = p["title"] = t.strip()[:80]
    d = ev.decision
    for c in d.candidates:
        c["chosen"] = c is pick
    return Verdict(True, rules, d, parts=parts)


def check_promote(ctx: "Ctx", spec, task_id: str) -> Verdict:
    """Mid-work divide of ONE task of a hand_out unit: the task becomes a child unit (kernel/midwork.py).
    The same hard limits as divide (depth, rights, units made and live, the minimum budget per child) and
    the child limits the kernel checks before any child runs (kernel/child.limit_problems)."""
    from kernel.child import limit_problems
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    cfg = {"min_child_usd": 0.5, **mode_mod.unfold_config()}
    rules = _child_rights(ctx)
    if not all(r["passed"] for r in rules):
        return Verdict(False, rules, tasks=1)
    left = tree.units_left()
    live_max = int(tree.cfg["max_live_units"])
    usd = spec.usd
    problems = [p for p in limit_problems(ctx, spec, {}) if not p.startswith("budget $")]
    rules += [_rule("units left", left >= 1, f"{left} more unit(s) may be made in this run (max "
                                             f"{tree.cfg['max_units']})"),
              _rule("live units", len(tree.live) + 1 <= live_max, f"{len(tree.live)} running + 1 new (max {live_max})"),
              _rule("min budget per child", usd is None or usd >= cfg["min_child_usd"] - 1e-9,
                    f"task {task_id}'s share ${usd if usd is not None else 'unlimited'} as the child's carve "
                    f"(min ${cfg['min_child_usd']})"),
              _rule("a strictly smaller part", not problems, "; ".join(problems) or
                    "its done checks are a proper part of the unit's, its sources quote the goal, its paths are "
                    "the task's")]
    ok = all(r["passed"] for r in rules if r["hard"])
    part = {"cid": spec.cid, "title": spec.title, "owns": spec.owns,
            "done_checks": [d.id for d in spec.charter.done_checks], "budget_usd": usd, "task": task_id}
    return Verdict(ok, rules, spec if ok else None, parts=[part], tasks=1)


def check_help(out: dict) -> Verdict:
    q = (out.get("question") or "").strip()
    return Verdict(bool(q), [_rule("a question for the human", bool(q), q[:200] or "no question given")])


def check_alarm(out: dict, raised: bool) -> Verdict:
    a = out.get("alarm") if isinstance(out.get("alarm"), dict) else {}
    ok = a.get("type") in alarms.TYPES and bool((a.get("why") or "").strip())
    return Verdict(ok and not raised, [
        _rule("an alarm type and why", ok, f"{a.get('type')}: {(a.get('why') or '')[:200]}" if ok else
              f"needs alarm.type in {list(alarms.TYPES)} and alarm.why"),
        _rule("one alarm per choice", not raised, "already raised one" if raised else "first alarm")])


def check(ctx: "Ctx", charter: "Charter", ev: Evidence, tool: str | None, out: dict, raised: bool) -> Verdict:
    if tool == "work_myself":
        return Verdict(True, [_rule("work_myself is always allowed", True, "one worker does the job")])
    if tool == "hand_out":
        return check_hand_out(ctx, charter, ev)
    if tool == "divide":
        return check_divide(ctx, charter, ev, out)
    if tool == "ask_for_help":
        return check_help(out)
    if tool == "raise_alarm":
        return check_alarm(out, raised)
    return Verdict(False, [_rule("a known tool", False, f"{tool!r} is not one of {list(TOOLS)}")])


# ---------------------------------------------------------------------------
# The loop: choose, check, re-choose, fall back
# ---------------------------------------------------------------------------

def choose(ctx: "Ctx", charter: "Charter") -> tuple[mode_mod.Choice, object]:
    """The unit's structure: (Choice with mode execute|delegate|unfold, plan) as _choose_mode returns it:
    plan is the TaskGraph (delegate), the Decision (unfold) or None. May raise NeedsHuman (ask_for_help,
    an alarm that reached the human) or UnitStop (unsafe_action)."""
    forced_old = ctx.options.get("mode") if ctx.options.get("mode") in FORCED else None
    try:
        ev = gather(ctx, charter, forced_old or "auto")
        return _loop(ctx, charter, ev, forced_old)
    finally:
        if ctx.plan_prefetch is not None:  # the speculative plan isn't used: let it finish, release its money
            delegate.drop_prefetch(ctx)


def _loop(ctx: "Ctx", charter: "Charter", ev: Evidence, forced_old: str | None) -> tuple:
    refused: dict[str, str] = {}
    raised = False
    call = None
    note = None
    last = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if forced_old and attempt == 1:
            by, forced = ctx.unit_id, True
            out = {"tool": FORCED[forced_old], "reason": f"forced by a debug switch: {FORCED[forced_old]}"}
        elif forced_old:  # a refused forced tool falls back as before: the kernel's rule picks the next one
            by, forced = "kernel", False
            tool, why = rule_of_thumb(ev, refused)
            out = {"tool": tool, "reason": f"the forced tool was refused; the kernel's rule picks {tool}: {why}"}
        else:
            by, forced = ctx.unit_id, False
            if call is None:
                text = prompt(ctx, charter, ev) + "\n\n" + _rule_line(ev, refused)
            else:
                text = rechoice_prompt(last[0], last[1], refused, ev, MAX_ATTEMPTS - attempt + 1, note)
            call, out = _ask(ctx, text, attempt, call)
        tool = out.get("tool")
        reason = (out.get("reason") or "").strip() or "(no reason given)"
        _log_choice(ctx, ev, refused, tool, reason, attempt, by, forced, out)
        verdict = check(ctx, charter, ev, tool, out, raised)
        structural = tool in OLD_NAME
        if verdict.accepted and structural:
            _log_checked(ctx, tool, verdict, attempt, "proceed")
            return _finish(ctx, ev, tool, reason, by, verdict, refused)
        if verdict.accepted and tool == "ask_for_help":
            _log_checked(ctx, tool, verdict, attempt, "proceed")
            alarms.ask_human(ctx, out["question"].strip(), source="chooser")
            alarms.check_pause(ctx)  # raises NeedsHuman: the run pauses; the answer comes back as a clarification
        nxt = "re_choose" if attempt < MAX_ATTEMPTS else "fallback"
        _log_checked(ctx, tool, verdict, attempt, nxt)
        note = None
        if verdict.accepted and tool == "raise_alarm":
            raised = True
            a = out["alarm"]
            alarms.signal(ctx, a["type"], a["why"].strip(), source="chooser")
            if a["type"] == "unsafe_action":
                from kernel.unit import UnitStatus
                from kernel.unit_runner import UnitStop
                raise UnitStop(UnitStatus.guard_blocked, a["why"].strip()[:300])
            alarms.check_pause(ctx)  # an alarm that reached the human pauses the run
            note = (f"Your {a['type']} alarm was raised and routed by the functions table. Now choose how to do "
                    f"the work.")
        else:
            refused[str(tool)] = verdict.refused or "refused"
        last = (tool, {"rules": verdict.rules})
    # the kernel's fallback: work_myself always passes
    reason = "fallback after " + "; ".join(f"{t} refused ({w})" for t, w in refused.items()) if refused else \
        "fallback: no structural tool was chosen"
    _log_choice(ctx, ev, refused, "work_myself", reason, MAX_ATTEMPTS + 1, "kernel", False, {}, fallback=True)
    verdict = check(ctx, charter, ev, "work_myself", {}, raised)
    _log_checked(ctx, "work_myself", verdict, MAX_ATTEMPTS + 1, "proceed")
    return _finish(ctx, ev, "work_myself", reason, "kernel", verdict, refused)


def _log_choice(ctx, ev, refused, tool, reason, attempt, by, forced, out, fallback=False, when="start",
                evidence=None) -> None:
    parts = out.get("parts") if isinstance(out.get("parts"), list) else None
    extra = {"fallback": True} if fallback else {}
    if when != "start":
        extra["midwork"] = out.get("midwork") or {}
    ctx.log.ours("unit_choice", f"{tool}{' (forced)' if forced else ''}{' (kernel)' if by == 'kernel' else ''}: "
                                f"{reason}"[:120],
                 s="S3", unit_id=ctx.unit_id, tool=tool, reason=reason, when=when, attempt=attempt, by=by,
                 forced=forced, parts=parts, grouping=out.get("grouping") or None, tasks=None,
                 question=out.get("question") or None, alarm=out.get("alarm") or None,
                 evidence=evidence if evidence is not None else ev.as_event(refused), **extra)


def _log_checked(ctx, tool, verdict: Verdict, attempt: int, nxt: str, when: str = "start",
                 by: str | None = None) -> None:
    ctx.log.ours("unit_choice_checked", f"{tool}: {'accepted' if verdict.accepted else 'REFUSED'}"
                                        f"{'' if verdict.accepted else ' · ' + (verdict.refused or '')}"
                                        f" · next {nxt}"[:120],
                 s="S5", unit_id=ctx.unit_id, tool=tool, accepted=verdict.accepted, attempt=attempt,
                 rules=verdict.rules, refused=verdict.refused, next=nxt, parts=verdict.parts, tasks=verdict.tasks,
                 when=when, by=by or ctx.unit_id)


def _finish(ctx: "Ctx", ev: Evidence, tool: str, reason: str, by: str, verdict: Verdict, refused: dict) -> tuple:
    """The settled choice, written the old way too (unfold_decision, work_mode_chosen) for older readers."""
    old = OLD_NAME[tool]
    why = reason
    if refused and not reason.startswith("fallback"):
        why += "; refused before: " + "; ".join(f"{t} ({w})" for t, w in refused.items())
    inputs = ev.inputs()
    plan = None
    if tool == "hand_out":
        plan, final = verdict.payload
        inputs = {**inputs, **final.inputs}
    elif tool == "divide":
        plan = verdict.payload
    elif ev.plan is not None:  # a refused hand_out: keep what the planner found
        tg, problem = ev.plan
        inputs = {**inputs, "plan_valid": tg is not None, "graph_width": tg.width if tg is not None else 0}
    choice = mode_mod.Choice(old, why, ev.requested, inputs)
    d = ev.decision
    if d is not None:  # the units that weigh the structure log unfold_decision, as before
        if tool != "divide":
            for c in d.candidates:
                c["chosen"] = c["kind"] == old
        if d.chosen != old:
            d.reason = f"{tool} ({by}): {why}; the evaluator's pick was {d.chosen}: {d.reason}"
            d.chosen = old
        ctx.log.ours("unfold_decision", f"{d.chosen}: {d.reason}"[:120], **d.as_event())
    ctx.log.ours("work_mode_chosen", f"{choice.mode}: {choice.reason}"[:120], **choice.as_event(), tool=tool, by=by)
    return choice, plan
