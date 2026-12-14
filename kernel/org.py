"""Stage 3: one level of unfolding, at the root unit.

decide_structure (step 4)   activity model -> drivers -> the evaluator (kernel/mode.py) -> unfold_decision
Unfolding (steps 5-7)       child charters, the interface registry, children in parallel, commitments,
                            integration, spot checks, the report's structure section
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from kernel import activities as act_mod, drivers as drv_mod, mode as mode_mod

if TYPE_CHECKING:
    from kernel.charter import Charter
    from kernel.unit_runner import Ctx


def decide_structure(ctx: "Ctx", charter: "Charter", choice: mode_mod.Choice) -> mode_mod.Decision:
    """Execute, delegate or unfold, logged as unfold_decision with every candidate and number.
    Small jobs (the Stage 2 rule says execute) and forced execute/delegate skip the model calls."""
    requested = choice.requested
    if requested in ("execute", "delegate") or (requested == "auto" and not choice.candidate):
        kind = requested if requested != "auto" else "execute"
        why = f"asked for {requested}" if requested != "auto" else f"{choice.reason}: no activity model needed"
        d = mode_mod.Decision(kind, why, [{"kind": kind, "name": kind, "children": [], "terms": {}, "net": 0.0,
                                           "rules": [{"rule": "Stage 2 rule" if requested == "auto" else "forced",
                                                      "passed": True, "detail": choice.reason}],
                                           "passed": True, "chosen": True}],
                              {**choice.inputs, "activity_model": False}, requested)
        _log(ctx, d)
        return d
    ag, why = act_mod.model(ctx, charter)
    if ag is None:
        kind = "delegate"  # a candidate without a usable activity model: Stage 2 decides (planner)
        d = mode_mod.Decision(kind, f"no valid activity model ({why}): the Stage 2 planner decides", [],
                              {**choice.inputs, "activity_model": False}, requested)
        _log(ctx, d)
        return d
    rows, coupling = drv_mod.assess(ctx, ag)
    d = mode_mod.evaluate(ag, rows, coupling, charter.model_dump(), ctx.ledger.left_usd(), mode_mod.unfold_config(),
                          requested, ctx.task.limits.max_parallel)
    d.inputs = {**choice.inputs, **d.inputs, "activity_model": True}
    d.ag, d.rows, d.coupling = ag, rows, coupling
    _log(ctx, d)
    return d


def _log(ctx: "Ctx", d: mode_mod.Decision) -> None:
    ctx.log.ours("unfold_decision", f"{d.chosen}: {d.reason}"[:120], **d.as_event())


class Unfolding:
    """Steps 5-7 (filled in by those steps)."""

    def __init__(self, ctx, charter, decision, audit_fn):
        self.ctx, self.charter, self.decision, self.audit_fn = ctx, charter, decision, audit_fn

    def run(self):
        raise NotImplementedError("unfold runs arrive in Stage 3 steps 5-7")
