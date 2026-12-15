"""Stage 2, step 1: execute or delegate. A plain rule, logged with its inputs (work_mode_chosen).

One mode (docs/one_mode_plan.md): these rules and the evaluator below no longer pick the structure.
They are the EVIDENCE kernel/choice.py shows the unit's agent, which chooses its own tool
(work_myself = execute, hand_out = delegate, divide = unfold). Rules marked `hard` are limits the
kernel enforces on that choice; the others are advice. `requested` other than auto is the hidden
debug flag (--mode) that forces a tool.

    execute   one worker does the whole job (Stage 1)
    delegate  a planner splits the job into tasks; workers run them in parallel; the unit decides

`auto` makes the job a *delegate candidate* when it is big:
  - the task says size medium or large, or
  - the charter has at least `delegate_min_checks` done checks AND names at least 3 separate
    files or modules.
A candidate is only delegated if the planner then finds parts that can run side by side
(graph width >= 2); otherwise the unit executes ("no parallel parts"). Many done checks on
their own don't count: demo-01 has 11 for one small function.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

MODES = ("execute", "delegate", "unfold", "auto")
BIG_SIZES = {"medium", "large"}
MIN_FILES = 3

# file names (with an extension we know) and dotted module paths written in backticks
_FILE = re.compile(r"(?<![\w/.-])((?:[\w-]+/)*[\w-]+\.(?:py|js|mjs|ts|tsx|jsx|html|css|json|ya?ml|toml|md|sql|sh))\b")
_MODULE = re.compile(r"`([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+)`")


def named_files(texts: list[str]) -> list[str]:
    """Separate files or modules the charter names (inspectable: listed in the event)."""
    found: set[str] = set()
    for t in texts:
        found |= {m.lower() for m in _FILE.findall(t or "")}
        for m in _MODULE.findall(t or ""):
            parts = m.split(".")
            if parts[-1] not in {"py", "js", "ts", "md"}:  # not a file name we already counted
                found.add(m.lower())
    return sorted(found)


def charter_texts(charter: dict) -> list[str]:
    out = [charter.get("transformation") or charter.get("deliverable") or ""]
    for d in charter.get("done_checks") or []:
        out += [d.get("text") or d.get("test_idea") or "", d.get("source_trace") or d.get("source") or ""]
    for c in charter.get("constraints") or []:
        out += [c.get("text") or "", c.get("source_trace") or c.get("source") or ""]
    return out


@dataclass
class Choice:
    mode: str  # execute | delegate (after the planner) ; "candidate" before it
    reason: str
    requested: str
    inputs: dict = field(default_factory=dict)

    @property
    def candidate(self) -> bool:
        return self.mode == "candidate"

    def as_event(self) -> dict:
        return asdict(self)


def choose(requested: str, size: str | None, charter: dict, min_checks: int = 8) -> Choice:
    """Before planning. Returns execute, delegate (forced), or candidate (auto, big job)."""
    if requested not in MODES:
        raise ValueError(f"mode must be one of {MODES}, not {requested!r}")
    files = named_files(charter_texts(charter))
    checks = len(charter.get("done_checks") or [])
    inputs = {"size": size, "done_checks": checks, "files_named": files, "min_checks": min_checks,
              "min_files": MIN_FILES}
    if requested == "execute":
        return Choice("execute", "asked for execute", requested, inputs)
    if requested in ("delegate", "unfold"):
        return Choice("candidate", f"asked for {requested}", requested, inputs)
    if size in BIG_SIZES:
        return Choice("candidate", f"the task is {size}", requested, inputs)
    if checks >= min_checks and len(files) >= MIN_FILES:
        return Choice("candidate", f"{checks} done checks across {len(files)} files", requested, inputs)
    why = [f"size {size or 'unknown'}"]
    why.append(f"{checks} done check{'s' * (checks != 1)}" + (f" (< {min_checks})" if checks < min_checks else ""))
    why.append(f"{len(files)} file{'s' * (len(files) != 1)} named" + (f" (< {MIN_FILES})" if len(files) < MIN_FILES
                                                                        else ""))
    return Choice("execute", "small job: " + ", ".join(why), requested, inputs)


def after_plan(choice: Choice, plan_ok: bool, width: int, problem: str | None = None) -> Choice:
    """The final choice once the planner has answered (only for candidates)."""
    inputs = {**choice.inputs, "plan_valid": plan_ok, "graph_width": width}
    if not plan_ok:
        return Choice("execute", f"{choice.reason}, but no valid plan ({problem or 'invalid'}): one worker does it",
                      choice.requested, inputs)
    if width < 2 and choice.requested == "auto":
        return Choice("execute", f"{choice.reason}, but the planner found no parallel parts (width {width})",
                      choice.requested, inputs)
    return Choice("delegate", f"{choice.reason}; plan has width {width}", choice.requested, inputs)


# ---------------------------------------------------------------------------
# Stage 3, step 4: the unfold evaluator. Execute, delegate or unfold, by explicit rules in code.
# The LLM proposed the activities (step 2) and labelled the drivers (step 3); code generates the
# candidate structures, scores every one, and chooses. Every rule result and term is logged.
# ---------------------------------------------------------------------------

SIMPLER = {"execute": 0, "delegate": 1, "unfold": 2}


@dataclass
class Decision:
    chosen: str  # execute | delegate | unfold
    reason: str
    candidates: list[dict]
    inputs: dict
    requested: str = "auto"
    ag: object = None  # the activity graph, drivers and coupling it was made from (not logged twice)
    rows: list | None = None
    coupling: dict | None = None

    @property
    def best(self) -> dict | None:
        return next((c for c in self.candidates if c.get("chosen")), None)

    def as_event(self) -> dict:
        return {"chosen": self.chosen, "reason": self.reason, "candidates": self.candidates, "inputs": self.inputs,
                "requested": self.requested}


def unfold_config() -> dict:
    from kernel import config
    return dict(config.load_engines().get("unfold") or {})


def _groups_by(acts: list, rows: dict, key) -> list[list[str]]:
    """Connected components of activities joined when key(a, b) is true."""
    parent = {a.id: a.id for a in acts}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, a in enumerate(acts):
        for b in acts[i + 1:]:
            if key(a, b):
                parent[find(a.id)] = find(b.id)
    comps: dict[str, list[str]] = {}
    for a in acts:
        comps.setdefault(find(a.id), []).append(a.id)
    return sorted(comps.values(), key=lambda g: [x for x in (a.id for a in acts)].index(g[0]))


def candidate_groupings(ag, rows: list[dict], coupling: dict, max_children: int) -> list[tuple[list[list[str]], list[str]]]:
    """Code clustering. G1: activities that share a part of the world (an area or a touched
    file) stay together. G2: G1's groups merged further where they share a technology label.
    Groupings with one group are no split; more than max_children are merged down by links.
    Returns (groups, held) pairs: `held` are activities the parent keeps (see attach_arealess)."""
    from kernel.drivers import _test_dir
    from kernel.plan import overlap
    by = {r["id"]: r for r in rows}
    acts = ag.activities
    links = coupling.get("links") or []
    arealess = {a.id for a in acts if not by[a.id]["environment"]["areas"]}

    def same_place(a, b):
        if a.id in arealess or b.id in arealess:  # tests and docs are no part of the world: they don't
            return False                          # glue groups (live demo-10: `tests/` glued every test file)
        return bool(set(by[a.id]["environment"]["areas"]) & set(by[b.id]["environment"]["areas"])) or \
            any(overlap(p, q) for p in a.touches for q in b.touches if not (_test_dir(p) or _test_dir(q)))
    g1 = _groups_by(acts, by, same_place)

    def same_tech(a, b):
        if a.id in arealess or b.id in arealess:
            return False
        return same_place(a, b) or by[a.id]["labels"]["technology"] == by[b.id]["labels"]["technology"]
    g2 = _groups_by(acts, by, same_tech)
    deps = {a.id: list(a.depends_on) for a in acts}

    def attach_arealess(groups):
        """An activity with no area of its own (only tests or docs) isn't a part of the world: it
        joins the group of what it tests (its dependencies, else its most linked activity). Found
        live: demo-06's tests-only activity became a child of its own, which could never pass S1.
        One whose dependencies sit in several groups is cross-cutting: the parent keeps it and
        checks it at integration (live demo-10: tests of all three packages landed in one child)."""
        placed = [list(g) for g in groups if any(a not in arealess for a in g)]
        if not placed:
            return [list(g) for g in groups], []
        held: list[str] = []
        todo = [a.id for a in acts if a.id in arealess]
        for _ in range(len(todo) + 1):  # an arealess activity may depend on another one: repeat
            left = []
            for a in todo:
                where = {i for d in deps[a] for i, g in enumerate(placed) if d in g}
                if any(d in held for d in deps[a]) or len(where) > 1:
                    held.append(a)
                elif where:
                    placed[where.pop()].append(a)
                elif any(d in todo for d in deps[a]) and _ < len(todo):
                    left.append(a)  # wait for its arealess dependency to be placed
                else:
                    score = [sum(1 for l in links if a in (l["a"], l["b"]) and {l["a"], l["b"]} & set(g))
                             for g in placed]
                    if max(score) > 0:
                        placed[score.index(max(score))].append(a)
                    else:
                        held.append(a)
            todo = left
            if not todo:
                break
        return placed, held + todo
    out = []
    for g, held in (attach_arealess(g1), attach_arealess(g2)):
        g = [list(x) for x in g]
        while len(g) > max_children:  # merge the two most linked groups
            best = max(((i, j) for i in range(len(g)) for j in range(i + 1, len(g))),
                       key=lambda ij: sum(1 for l in links if {l["a"], l["b"]} & set(g[ij[0]])
                                          and {l["a"], l["b"]} & set(g[ij[1]])))
            g[best[0]] += g.pop(best[1])
        if len(g) >= 2 and (g, held) not in out:
            out.append((g, held))
    return out


def _mentions(text: str, owns: list[str]) -> bool:
    """Does a done check's text name a path (or a top folder, as a word) that `owns` holds?"""
    import re
    for o in owns:
        n = o.rstrip("/")
        if n and n in text:
            return True
        if o.endswith("/"):
            word = n.split("/")[-1]
            if len(word) >= 3 and re.search(rf"(?<![\w/.]){re.escape(word)}(?![\w])", text):
                return True
    return False


def evaluate(ag, rows: list[dict], coupling: dict, charter: dict, budget_usd: float | None, cfg: dict,
             requested: str = "auto", max_parallel: int = 3, depth_left: int = 1, units_left: int | None = None,
             owns: list[str] | None = None) -> Decision:
    """Score execute, delegate and each unfold grouping; choose the best that passes its rules
    (ties go to the simpler structure). Pure: everything it uses is in its arguments."""
    from kernel import activities as act_mod
    from kernel.drivers import area as drv_area
    w = cfg["weights"]
    unit_owns = owns  # a child's own slice (Stage 4); `owns` below is each candidate child's
    acts = {a.id: a for a in ag.activities}
    by = {r["id"]: r for r in rows}
    links = coupling.get("links") or []
    est_tasks = sum(cfg["tasks_per_activity"].get(a.uncertainty, 2) for a in ag.activities)
    width_ = act_mod.width(ag)
    proj_ctx = cfg["context_base"] + cfg["context_per_task"] * est_tasks
    proj_dec = cfg["decisions_per_task"] * est_tasks
    overloaded = proj_ctx > cfg["breaking_context"] or proj_dec > cfg["breaking_decisions"]
    parent_dcs = [d.get("id") for d in charter.get("done_checks") or []]
    goal = (charter.get("goal") or "").strip()
    inputs = {"activities": len(acts), "est_tasks": est_tasks, "activity_width": width_,
              "projected_delegate_context": proj_ctx, "projected_delegate_decisions": proj_dec,
              "breaking_context": cfg["breaking_context"], "breaking_decisions": cfg["breaking_decisions"],
              "overloaded_as_delegate": overloaded, "budget_usd": budget_usd, "links": len(links),
              "calibration_runs": cfg.get("calibration_runs"), "depth_left": depth_left, "units_left": units_left}
    cands: list[dict] = []

    # execute: always available; one worker drowns past execute_max_tasks
    over = max(0, est_tasks - cfg["execute_max_tasks"])
    cands.append(_cand("execute", [], [{"rule": "always available", "passed": True, "detail": "one worker"}],
                       {"overload": -over * w["overload_task"]}))

    # delegate: Stage 2; needs parallel parts; the parent's load grows with the tasks
    penalty = 0.0
    if overloaded:
        penalty = (max(0, proj_ctx - cfg["breaking_context"]) / 1000 * w["context_per_1k"] +
                   max(0, proj_dec - cfg["breaking_decisions"]) * w["decision"])
    cands.append(_cand("delegate", [], [
        {"rule": "parallel parts", "passed": width_ >= 2, "detail": f"activity graph width {width_} (needs 2)"},
    ], {"parallel": (min(width_, max_parallel) - 1) * w["parallel"], "plan_cost": -w["plan_cost"],
        "parent_overload": -penalty}))

    # unfold: each code grouping
    dc_text = {d.get("id"): f"{d.get('test_idea', '')} {d.get('source_trace', '')}"
               for d in charter.get("done_checks") or []}
    for gi, (groups, held) in enumerate(candidate_groupings(ag, rows, coupling, cfg["max_children"])):
        k = len(groups)
        where = {a: i for i, g in enumerate(groups) for a in g}
        inner = [l for l in links if l["a"] in where and l["b"] in where]  # links to held work are the parent's
        crossing = [l for l in inner if where[l["a"]] != where[l["b"]]]
        ratio = round(len(crossing) / len(inner), 3) if inner else 0.0
        # The unit's own test folder isn't a child's: each child gets tests/<unit>/<cid>/ (contracts.child_owns).
        # Found live (7ae1c320): every activity in c2's slice touched tests/c2/, so both candidates clashed on it.
        own_tests = {o for o in unit_owns or [] if o.endswith("/") and drv_area(o) is None}
        g_owns = [sorted({t for a in g for t in acts[a].touches if t not in own_tests}) for g in groups]
        # Cross-cutting done checks stay with the parent: those of held activities, and any that
        # names another child's files or top folder (live demo-10: "each package has its own test
        # file" and "no package imports another" went to the ledger child, which couldn't pass them).
        held_dcs = {d for a in held for d in acts[a].done_checks}
        for i, g in enumerate(groups):
            for d in {d for a in g for d in acts[a].done_checks}:
                if any(_mentions(dc_text.get(d, ""), g_owns[j]) for j in range(k) if j != i):
                    held_dcs.add(d)
        held_dcs_sorted = sorted(held_dcs, key=lambda d: parent_dcs.index(d) if d in parent_dcs else 99)
        from kernel.plan import covers as _covers, overlap as _ov
        held_paths = sorted({t for a in held for t in acts[a].touches
                             if not any(_ov(t, o) for ow in g_owns for o in ow)})
        children, rules = [], []
        per_child_usd = round(budget_usd * (1 - cfg["parent_reserve"]) / k, 4) if budget_usd is not None else None
        for i, g in enumerate(groups):
            cid = f"c{i + 1}"
            owns = g_owns[i]
            dcs = sorted({d for a in g for d in acts[a].done_checks} - held_dcs,
                         key=lambda d: parent_dcs.index(d) if d in parent_dcs else 99)
            others = [t for j, h in enumerate(groups) if j != i for a in h for t in acts[a].touches]
            from kernel.plan import overlap
            clash = sorted({o for o in owns for t in others if overlap(o, t)})
            sib = sorted({where[l["b"] if where[l["a"]] == i else l["a"]] + 1 for l in crossing
                          if i in (where[l["a"]], where[l["b"]])})
            loads = [by[a]["labels"]["decision_load"] for a in g]
            sources = " ... ".join(acts[a].source_trace for a in g)
            children.append({"cid": cid, "activities": g, "owns": owns, "done_checks": dcs,
                             "title": " + ".join(acts[a].name for a in g), "budget_usd": per_child_usd})
            rules += [
                {"rule": f"{cid} S1: checkable outcome", "hard": True, "passed": bool(dcs),
                 "detail": f"done checks {dcs or 'none'}"},
                {"rule": f"{cid} S1: own environment slice", "hard": True, "passed": not clash,
                 "detail": "disjoint paths" if not clash else f"shares {', '.join(clash)}"},
                {"rule": f"{cid} S1: decisions of its own", "passed": any(x in ("med", "high") for x in loads),
                 "detail": f"decision load {', '.join(loads)} (needs med+)"},
                {"rule": f"{cid} S1: few sibling links", "passed": len(sib) <= cfg["max_sibling_links"],
                 "detail": f"linked to {len(sib)} sibling(s) (max {cfg['max_sibling_links']})"},
                {"rule": f"{cid} strictly smaller", "hard": True,
                 "passed": bool(dcs) and set(dcs) < set(parent_dcs) and sources.strip() != goal,
                 "detail": f"{len(dcs)} of {len(parent_dcs)} done checks"},
            ]
        if held or held_dcs:
            rules.append({"rule": "parent keeps the cross-cutting part", "passed": True,
                          "detail": (f"activities {', '.join(held) or 'none'}; done checks "
                                     f"{', '.join(held_dcs_sorted) or 'none'}: checked and fixed by the parent "
                                     f"at integration")})
        outside = [] if unit_owns is None else sorted({o for ch in children for o in ch["owns"]
                                                       if not any(_covers(p, o) for p in unit_owns)})
        rules += [
            {"rule": "coupling ratio", "passed": ratio <= cfg["max_coupling"],
             "detail": f"{len(crossing)}/{len(inner)} links cross children = {ratio} (max {cfg['max_coupling']})"},
            {"rule": "parent load above the breaking point", "passed": overloaded or requested == "unfold",
             "detail": (f"delegate would need ~{proj_ctx} context tokens, {proj_dec:g} decisions "
                        f"(breaks at {cfg['breaking_context']} / {cfg['breaking_decisions']})") +
                       ("" if overloaded or requested != "unfold" else "; not required: unfold was asked for")},
            {"rule": "max children", "hard": True, "passed": k <= cfg["max_children"],
             "detail": f"{k} children (max {cfg['max_children']})"},
            {"rule": "depth left", "hard": True, "passed": depth_left >= 1,
             "detail": f"{depth_left} level(s) left below this unit"},
            {"rule": "units left in the run", "hard": True, "passed": units_left is None or k <= units_left,
             "detail": f"{k} new units, {units_left if units_left is not None else 'no'} cap left"},
            {"rule": "inside its own slice", "hard": True, "passed": not outside,
             "detail": "every child's paths are inside this unit's paths" if not outside else
                       f"{', '.join(outside[:3])} outside {', '.join(unit_owns or [])}"},
            {"rule": "min budget per child", "hard": True,
             "passed": per_child_usd is None or per_child_usd >= cfg["min_child_usd"],
             "detail": f"${per_child_usd} each (min ${cfg['min_child_usd']})"},
        ]
        unfold_ctx = cfg["context_base"] + cfg["child_context"] * k
        unfold_dec = cfg["child_decisions"] * k
        terms = {"parallel": (k - 1) * w["parallel"],
                 "smaller_parent_context": round((proj_ctx - unfold_ctx) / 1000 * w["context_per_1k"], 3),
                 "fewer_parent_decisions": round((proj_dec - unfold_dec) * w["decision"], 3),
                 "child_cost": -k * w["child_cost"], "registry_cost": -w["registry_cost"]}
        c = _cand("unfold", children, rules, terms)
        c.update(name=f"unfold {k} ({'by area' if gi == 0 else 'by area + technology'})", coupling_ratio=ratio,
                 parent_context=unfold_ctx, parent_decisions=unfold_dec,
                 parent_keeps={"activities": held, "done_checks": held_dcs_sorted, "paths": held_paths})
        cands.append(c)

    best = pick(cands, requested)
    best["chosen"] = True

    def ok(c):
        return all(r["passed"] for r in c["rules"])
    others = [c for c in cands if c is not best]
    why_not = "; ".join(f"{c['name']}: " + (f"fails {next(r['rule'] for r in c['rules'] if not r['passed'])}"
                                            if not ok(c) else f"net {c['net']:+.2f}") for c in others)
    forced_note = (f" (asked for {requested}, but no {requested} candidate passes its rules)"
                   if requested in ("delegate", "unfold") and best["kind"] != requested else "")
    reason = f"{best['name']} wins with net {best['net']:+.2f}{forced_note}" + (f"; {why_not}" if why_not else "")
    return Decision(best["kind"], reason, cands, inputs, requested)


def pick(cands: list[dict], requested: str = "auto") -> dict:
    """The best candidate that passes all its rules; ties go to the simpler structure (execute,
    then delegate, then fewer children). A forced mode picks its kind if one passes; a rule,
    and above all a hard limit, is never waived. Execute always passes, so there is always one."""
    pool = [c for c in cands if all(r["passed"] for r in c["rules"])]
    if requested in ("execute", "delegate", "unfold"):
        pool = [c for c in pool if c["kind"] == requested] or pool
    return max(pool, key=lambda c: (round(c["net"], 6), -SIMPLER[c["kind"]], -len(c["children"])))


def _cand(kind: str, children: list, rules: list, terms: dict) -> dict:
    net = round(sum(terms.values()), 3)
    return {"kind": kind, "name": kind, "children": children, "rules": rules, "terms": terms, "net": net,
            "passed": all(r["passed"] for r in rules), "chosen": False}
