"""Stage 2: delegate mode. The unit plans, hands tasks to parallel workers, checks each one,
merges, and audits the whole. It keeps every decision; workers are extra hands.

Steps live here in order: plan (step 2), S2 rules (kernel/s2.py, step 3), packets and
workers (step 4), the scheduler (kernel/scheduler.py, step 5), integration (step 6).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from kernel import charter as charter_mod, mode as mode_mod, plan as plan_mod

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx


def folder_files(root) -> list[str]:
    out = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(part in {".git", "__pycache__", ".pytest_cache"} for part in p.relative_to(root).parts):
            out.append(rel)
    return out[:200]


def make_plan(ctx: "Ctx", charter: charter_mod.Charter) -> tuple[plan_mod.TaskGraph | None, str | None]:
    """One planner call, code validation, at most one repair call. (graph, None) or (None, why)."""
    limits = ctx.task.limits
    work = ctx.sandbox.work
    call, res = ctx.call("plan", "planner", plan_mod.prompt(charter, folder_files(work), limits.max_tasks),
                         schema=plan_mod.plan_schema(), workdir=work)
    plan, errors = plan_mod.parse(res.structured)
    if plan is not None:
        errors = plan_mod.validate(plan, charter, limits.max_tasks)
    ctx.log.ours("plan_proposed", _plan_line(plan, errors, 0), round=0, call_id=call.call_id,
                 plan=plan.model_dump() if plan else None, errors=errors,
                 width=plan_mod.width(plan_mod.graph(plan)) if plan else 0)
    if errors:
        call, res = ctx.call("plan", "planner", plan_mod.repair_prompt(errors), schema=plan_mod.plan_schema(),
                             workdir=work, round_=1, resume=call)
        plan, errors = plan_mod.parse(res.structured)
        if plan is not None:
            errors = plan_mod.validate(plan, charter, limits.max_tasks)
        ctx.log.ours("plan_proposed", _plan_line(plan, errors, 1), round=1, call_id=call.call_id,
                     plan=plan.model_dump() if plan else None, errors=errors,
                     width=plan_mod.width(plan_mod.graph(plan)) if plan else 0)
    if errors or plan is None:
        return None, f"{len(errors)} problem(s) left after one repair: {errors[0] if errors else 'no plan'}"
    tg = plan_mod.TaskGraph(plan, ctx.run_dir / "taskgraph.json")
    tg.save()
    ctx.log.ours("plan_accepted", f"{len(plan.tasks)} tasks · width {tg.width} · "
                                  f"{len(plan.interfaces)} interfaces", taskgraph=tg.to_json())
    return tg, None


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
    tg, problem = make_plan(ctx, charter)
    final = mode_mod.after_plan(choice, tg is not None, tg.width if tg else 0, problem)
    return final, (tg if final.mode == "delegate" else None)
