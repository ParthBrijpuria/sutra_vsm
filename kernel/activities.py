"""Stage 3, step 2: the activity modeller (VIPLAN technological modelling).

From the root charter, one Sonnet call proposes an ACTIVITY graph: what has to be done, at a
coarser grain than tasks (a child may later split one activity into many tasks). Code checks
it: acyclic, every charter done check covered by some activity, every activity traced to the
goal's words (source_trace), sane paths. One repair round, then it fails clearly (the unit
then decides between execute and delegate without an unfold candidate).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, ValidationError

from kernel import charter as charter_mod
from kernel.charter import Charter, _inline_refs
from kernel.plan import TASK_ID, _nx, path_problem

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

FILE = "activities.json"


class Activity(BaseModel):
    id: str = Field(description="short id: A1, A2, ...")
    name: str
    outputs: list[str] = Field(description="what exists when it's done: files, endpoints, commands")
    done_checks: list[str] = Field(description="the charter done check ids (dc1, ...) this activity delivers")
    depends_on: list[str] = Field(default_factory=list, description="activity ids that must be done first")
    skills: list[str] = Field(default_factory=list, description="skills/tools it needs, e.g. python, typescript, "
                                                                "http, sql, cli, html/css")
    touches: list[str] = Field(description="files or folders (ending in /) it creates or changes")
    services: list[str] = Field(default_factory=list, description="outside things it talks to: an HTTP API, a "
                                                                  "database, a browser, a CLI")
    uncertainty: Literal["low", "med", "high"] = "med"
    source_trace: str = Field(description="the exact words of the goal this activity comes from")


class ActivityGraph(BaseModel):
    activities: list[Activity]


def schema() -> dict:
    s = _inline_refs(ActivityGraph.model_json_schema())
    s["title"] = "activities"
    return s


def graph(ag: ActivityGraph):
    g = _nx().DiGraph()
    for a in ag.activities:
        g.add_node(a.id)
    for a in ag.activities:
        for d in a.depends_on:
            if d in g:
                g.add_edge(d, a.id)
    return g


def validate(ag: ActivityGraph, charter: Charter) -> list[str]:
    errors: list[str] = []
    ids = [a.id for a in ag.activities]
    if not ids:
        return ["no activities"]
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"activity id {i} is used more than once")
    for i in ids:
        if not TASK_ID.match(i):
            errors.append(f"activity id {i!r} must be short letters/digits (e.g. A1)")
    known = set(ids)
    for a in ag.activities:
        for d in a.depends_on:
            if d not in known or d == a.id:
                errors.append(f"{a.id} depends on {d}, which isn't another activity")
    g = graph(ag)
    if not _nx().is_directed_acyclic_graph(g):
        cyc = _nx().find_cycle(g)
        errors.append("dependency cycle: " + " -> ".join([x for x, _y in cyc] + [cyc[0][0]]))
    dcs = [d.id for d in charter.done_checks]
    for a in ag.activities:
        for d in a.done_checks:
            if d not in dcs:
                errors.append(f"{a.id} delivers {d}, which isn't a charter done check")
        if not a.touches:
            errors.append(f"{a.id} touches no files")
        for t in a.touches:
            prob = path_problem(t)
            if prob:
                errors.append(f"{a.id} touches {t!r}: {prob}")
        if not charter_mod.is_grounded(a.source_trace or "", [charter.goal, *charter.clarifications]):
            errors.append(f"{a.id} ({a.name}) doesn't trace to the goal: source_trace {a.source_trace!r} "
                          "isn't in the goal's words")
    covered = {d for a in ag.activities for d in a.done_checks}
    missing = [d for d in dcs if d not in covered]
    if missing:
        errors.append(f"charter done checks no activity delivers: {', '.join(missing)}")
    return errors


def parse(structured) -> tuple[ActivityGraph | None, list[str]]:
    try:
        return ActivityGraph.model_validate(structured or {}), []
    except ValidationError as e:
        return None, [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:12]]


def prompt(charter: Charter, files: list[str], owns: list[str] | None = None, registry: str | None = None) -> str:
    lines = ["Model the ACTIVITIES this job needs. You don't write code and you don't assign people; you "
             "describe the work.", "", "GOAL (the user's words):", charter.goal, "",
             "TRANSFORMATION:", charter.transformation, "",
             "DONE CHECKS (each must be delivered by some activity):",
             *[f"- {d.id}: {d.test_idea}" for d in charter.done_checks], ""]
    if charter.constraints:
        lines += ["CONSTRAINTS:", *[f"- {c.text}" for c in charter.constraints], ""]
    if owns is not None:  # Stage 4: a child models its own slice, from what is really there
        lines += ["YOUR SLICE (the only paths you may create or change; model only work inside them):",
                  *[f"- {o}" for o in owns], ""]
        if registry:
            lines += ["SHARED INTERFACES YOU PROVIDE OR USE (read-only):", registry[:3000], ""]
    lines += ["FILES IN THE FOLDER NOW:", *([f"- {f}" for f in files] or ["(empty)"]), "",
              "RULES (code checks them; a graph that breaks one is sent back once):",
              "- An activity is a coherent piece of work with its own outputs: coarser than a task. Most jobs have "
              "2-8 activities; a small job may have one.",
              "- `touches` lists the files or folders (ending in /) it creates or changes; `services` the outside "
              "things it talks to; `skills` what it needs (python, typescript, http, cli, sql, html/css, ...).",
              "- `depends_on` only where one activity really needs another's output first. No cycles.",
              "- Every done check id appears in some activity's `done_checks`.",
              "- `source_trace` quotes the goal's exact words the activity comes from. Never invent work.",
              "- `uncertainty`: how sure you are about what it takes (low/med/high)."]
    return "\n".join(lines)


def repair_prompt(errors: list[str]) -> str:
    return ("Code checked your activity graph and found these problems:\n" + "\n".join(f"- {e}" for e in errors) +
            "\n\nReturn the whole corrected graph (same format). Keep what was fine.")


def model(ctx: "Ctx", charter: Charter, *, purpose: str = "activities") -> tuple[ActivityGraph | None, str | None]:
    """One modeller call, code validation, at most one repair. (graph, None) or (None, why)."""
    from kernel.delegate import folder_files
    work = ctx.sandbox.work
    from kernel.child import REGISTRY_FILE
    reg = work / REGISTRY_FILE
    registry = reg.read_text(encoding="utf-8", errors="replace") if ctx.owns is not None and reg.is_file() else None
    call, res = ctx.call(purpose, "activity_modeller", prompt(charter, folder_files(work), ctx.owns, registry),
                         schema=schema(), workdir=work)
    ag, errors = parse(res.structured)
    if ag is not None:
        errors = validate(ag, charter)
    _log(ctx, ag, errors, 0, call.call_id)
    if errors:
        call, res = ctx.call(purpose, "activity_modeller", repair_prompt(errors), schema=schema(), workdir=work,
                             round_=1, resume=call)
        ag, errors = parse(res.structured)
        if ag is not None:
            errors = validate(ag, charter)
        _log(ctx, ag, errors, 1, call.call_id)
    if errors or ag is None:
        return None, f"{len(errors)} problem(s) left after one repair: {errors[0] if errors else 'no graph'}"
    (ctx.run_dir / FILE).write_text(json.dumps(ag.model_dump(), indent=2), encoding="utf-8")
    ctx.log.ours("activities_accepted", f"{len(ag.activities)} activities · width {width(ag)}",
                 activities=[a.model_dump() for a in ag.activities], width=width(ag))
    return ag, None


def width(ag: ActivityGraph) -> int:
    g = graph(ag)
    if not _nx().is_directed_acyclic_graph(g):
        return 0
    return max((len(gen) for gen in _nx().topological_generations(g)), default=0)


def _log(ctx, ag, errors, round_, call_id) -> None:
    n = len(ag.activities) if ag else 0
    ctx.log.ours("activities_proposed", (f"activities{' (repair)' if round_ else ''}: {n} · " +
                                         (f"{len(errors)} problem(s): {errors[0]}" if errors else "valid"))[:120],
                 round=round_, call_id=call_id, activities=[a.model_dump() for a in ag.activities] if ag else None,
                 errors=errors)
