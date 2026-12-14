"""S5 arbitration of structured changes and child charter grounding."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from kernel.charter import is_grounded
from kernel.functions import HUMAN, table_of
from kernel.plan import covers, path_problem
from kernel.tree import tree_of

if TYPE_CHECKING:
    from kernel.charter import Charter
    from kernel.unit_runner import Ctx


class ProposalDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    note: str = Field(default="", max_length=1200)
    child_id: str | None = Field(default=None, description="Direct child to adjust when the root proposes a change")
    paths: list[str] = Field(default_factory=list, max_length=24)
    budget_usd: float | None = Field(default=None, ge=0, description="Additional money to transfer for a budget action")
    goal: str | None = None
    loosen_constraints: list[str] = Field(default_factory=list)
    drop_done_checks: list[str] = Field(default_factory=list, description="For rescope, checks the parent takes over")


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["change_approach", "rescope", "resplit", "budget", "ask_human"]
    why: str = Field(min_length=1, max_length=500)
    details: ProposalDetails


def _log(ctx: Ctx, uid: str, subject: str, decision: str, rule: str, detail: str, *, by: str | None = None) -> str:
    ctx.log.ours("s5_decision", f"{subject}: {decision} ({rule})"[:120], unit_id=uid, subject=subject,
                 decision=decision, rule=rule, detail=detail, by=by or ctx.unit_id)
    return decision


def arbitrate(ctx: Ctx, charter: Charter, proposal: Proposal) -> str:
    """The parent decides on a child's proposal. Apply authorized changes through its org."""
    tree = tree_of(ctx)
    table = table_of(ctx)
    approver = ctx.parent_unit_id or ctx.unit_id
    owner = table.owner_for(approver, "accepting_s4")
    decision, rule, detail = _proposal_rule(ctx, charter, proposal)
    if decision == "accept" and owner == HUMAN:
        decision, rule, detail = "human", "accepting_s4", "No unit has authority to accept this proposal."
    if decision == "accept" and proposal.action != "change_approach":
        manager = tree.live.get(approver)
        org = manager.org if manager is not None else None
        cid = ctx.unit_id.rsplit(".", 1)[-1] if ctx.parent_unit_id else proposal.details.child_id
        if org is None or not cid:
            decision, rule, detail = "refuse", "no_assignment", "The proposal needs a managed child assignment."
        else:
            applied, detail = org.apply_s4(cid, proposal)
            if not applied:
                decision, rule = "refuse", "action_unavailable"
    return _log(ctx, ctx.unit_id, "proposal", decision, rule, detail, by=owner)


def _proposal_rule(ctx: Ctx, charter: Charter, proposal: Proposal) -> tuple[str, str, str]:
    details = proposal.details
    tree = tree_of(ctx)
    authorized_goal = tree.goal if ctx.unit_id == tree.root_id else charter.goal
    if details.goal is not None and details.goal != authorized_goal:
        return "human", "original_goal", "Only the human can change the original goal or the unit's assigned goal."
    if details.loosen_constraints or (details.drop_done_checks and
                                     (proposal.action != "rescope" or not (ctx.parent_unit_id or details.child_id))):
        return "human", "preserve_charter", "The proposal loosens a constraint or drops a done check."
    if proposal.action == "ask_human":
        return "human", "human_requested", proposal.why
    owns = ctx.owns
    if details.child_id:
        if ctx.parent_unit_id:
            return "refuse", "scope", "A child may only propose changes to its own assignment."
        spec = getattr(ctx.org, "specs", {}).get(details.child_id)
        owns = spec.owns if spec is not None else None
    if details.paths and (owns is None or any(
        path_problem(path) or not any(covers(owned, path) for owned in owns) for path in details.paths
    )):
        return "refuse", "scope", "The proposed paths exceed the unit's recorded file scope."
    if details.budget_usd is not None and proposal.action != "budget":
        ceilings = [n for n in (ctx.ledger.left_usd(), charter.budget.usd) if n is not None]
        if any(details.budget_usd > n for n in ceilings):
            return "refuse", "budget", "The proposal exceeds the available budget."
    return "accept", "inside_charter", "The proposal stays within the current charter."


def check_charter(ctx: Ctx, uid: str, charter: Charter, sources: list[str]) -> bool:
    """Check activity and acceptance sources against the run's original user goal."""
    goal = tree_of(ctx).goal
    traces = [*sources, *(check.source_trace for check in charter.done_checks)]
    # Registry and org-graph constraints are kernel records, with provenance checked separately.
    traces.extend(item.source_trace for item in charter.constraints
                  if item.source_trace != "the parent's org graph"
                  and not item.source_trace.startswith("interfaces/registry.json v"))
    bad = next((trace for trace in traces if not is_grounded(trace, [goal])), None)
    if not sources or bad is not None:
        detail = "No activity sources." if not sources else f"Source absent from the original goal: {bad[:160]!r}"
        _log(ctx, uid, "charter", "refuse", "original_goal", detail)
        return False
    _log(ctx, uid, "charter", "accept", "original_goal", "Activity and charter sources trace to the original goal.")
    return True
