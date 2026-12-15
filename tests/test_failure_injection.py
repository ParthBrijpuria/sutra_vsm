"""Stage 4, step 8: failure injection. Each failure is injected with the fake engine and is
contained at the right level (the unit itself, its parent, the kernel or the human)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from kernel import alarms, plan as plan_mod, s4
from kernel.child import run_child
from kernel.functions import HUMAN, table_of
from kernel.ledger import Ledger
from kernel.tree import RunTree, tree_of
from kernel.unit import UnitStatus
from kernel.unit_runner import NeedsHuman, UnitStop
from log.events import read_events
from tests.delegate_fakes import FILES, default_handlers, good_plan
from tests.stage3_fakes import duo_handlers, kit_charter, root  # noqa: F401  (fixture)
from tests.test_child import spec, worker_writes
from tests.test_delegate import charter_obj
from tests.test_unfold_audit import _run


def of(ctx, t):
    return [e.data for e in read_events(ctx.log.path) if e.type == t]


def routed(ctx):
    raised = {e["alarm_id"]: e for e in of(ctx, "alarm_raised")}
    return [(raised[r["alarm_id"]]["type"], raised[r["alarm_id"]]["unit_id"], r["to_unit"]) for r in of(ctx, "alarm_routed")]


def test_two_units_editing_the_same_file_are_refused_by_s2_before_any_work():
    p = good_plan()
    p["tasks"][1]["owns"].append("kit/money.py")  # T2 also claims T1's file
    problems = plan_mod.validate(plan_mod.Plan.model_validate(p), charter_obj())
    assert any("kit/money.py" in x and "T1" in x and "T2" in x for x in problems), problems


@pytest.mark.slow  # a whole two-child unfold, then the parent's spot check
def test_a_false_success_is_caught_by_the_parents_spot_check_with_evidence(root):
    ctx, _ = root(duo_handlers(), budget=3.0)
    status, *_ = _run(ctx)
    assert status == UnitStatus.done
    (ctx.sandbox.work / "words/text.py").write_text("def slug(s):\n    return s\n")  # c2's claim is now false
    ctx.org._spot_checks()
    mm = [m for m in of(ctx, "report_mismatch") if m.get("kind") == "spot_check"]
    assert [m["unit_id"] for m in mm] == [f"{ctx.unit_id}.c2"] and "dc2" in mm[0]["actual"]
    assert ctx.org.og.units[f"{ctx.unit_id}.c2"]["trust"] == "low"


def test_a_child_out_of_budget_gets_no_carve_and_raises_budget_exhausted_to_its_parent(root):
    ctx, eng = root(budget=0.5)
    r = run_child(ctx, spec(usd=0.8))
    assert r.status in (UnitStatus.budget_short, UnitStatus.guard_blocked) and not eng.specs
    assert routed(ctx) == [("budget_exhausted", r.unit_id, ctx.unit_id)]  # the parent that carves handles it
    assert not ctx.ledger.reserved
    assert r.unit_id not in tree_of(ctx).units and r.unit_id not in table_of(ctx).rows


def test_a_nested_carve_refusal_starts_at_the_refusing_parent(root):
    ctx, _ = root()
    tree = tree_of(ctx)
    parent_id = f"{ctx.unit_id}.c1"
    assert tree.admit(ctx.unit_id, parent_id, 1) is None
    table_of(ctx).add_unit(parent_id, ctx.unit_id, kit_charter(), depth=1)
    parent = replace(ctx, unit_id=parent_id, parent_unit_id=ctx.unit_id, depth=1, ledger=Ledger(0.5, 20, 100),
                     log=tree.log.for_unit(parent_id, ctx.unit_id))
    result = run_child(parent, spec(usd=0.8))
    assert result.status == UnitStatus.budget_short
    assert routed(ctx) == [("budget_exhausted", result.unit_id, parent_id)]
    assert result.unit_id not in tree.units and result.unit_id not in table_of(ctx).rows


def test_a_missing_dependency_escalates_once_to_s4_and_s5_rules_on_it(root):
    ctx, eng = root(default_handlers(s4_proposal=lambda *a: {
        "action": "change_approach", "why": "The parser is gone.", "details": {"note": "Stub the parser locally."}}))
    charter = kit_charter()
    advice = s4.interface_feedback(ctx, charter, "parser", False, "absent from registry", missing=True)
    assert "Stub the parser locally." in advice
    assert not s4.interface_feedback(ctx, charter, "parser", False, "absent from registry", missing=True)
    assert eng.counts["s4_proposal"] == 1  # escalated once, not on every retry
    assert [d["decision"] for d in of(ctx, "s5_decision")] == ["accept"]


def test_writing_outside_the_slice_is_blocked_by_the_kernel_with_an_alarm(root):
    ctx, _ = root(default_handlers(worker_result=worker_writes({**FILES["T2"], "kit/money.py": "x = 1\n"})))
    r = run_child(ctx, spec())
    assert r.status == UnitStatus.guard_blocked and not r.changes
    assert any(b["kind"] == "slice" for b in of(ctx, "guard_blocked"))
    kind, unit, to = next(x for x in routed(ctx) if x[0] == "unsafe_action")
    assert unit == r.unit_id and to == ctx.unit_id  # raised by the child, handled by its parent


def test_a_requirement_change_goes_to_s4_and_a_goal_change_stops_at_s5_for_the_human(root):
    ctx, eng = root(default_handlers(s4_proposal=lambda *a: {
        "action": "change_approach", "why": "New input format.", "details": {"goal": "Build a mobile game instead"}}))
    s4.enqueue_requirement_change(ctx, "Build a mobile game instead")
    with pytest.raises(NeedsHuman) as pause:
        s4.requirements(ctx, kit_charter())
    assert eng.counts["s4_proposal"] == 1 and of(ctx, "s4_proposal")  # S4 only proposed
    decision, = of(ctx, "s5_decision")
    assert decision["decision"] == "human" and decision["rule"] == "original_goal"
    assert pause.value.questions[0]["source"] == "s5" and not ctx.cancel.is_set() and alarms.pending(ctx)


@pytest.mark.parametrize("cap", ["depth", "units"])
def test_a_grandchild_past_the_depth_or_unit_cap_is_blocked_by_the_kernel(root, cap):
    ctx, eng = root(depth=1)  # a child unit trying to make a grandchild
    ctx.tree = RunTree(ctx, {"max_depth": 1} if cap == "depth" else {"max_units": 1})
    if cap == "depth":
        with pytest.raises(UnitStop):
            run_child(ctx, spec())
    else:
        assert run_child(ctx, spec()).status == UnitStatus.guard_blocked
    assert of(ctx, "guard_blocked")[0]["kind"] == cap
    assert not eng.specs and not ctx.ledger.reserved and not of(ctx, "budget_carved")
    assert [x[0] for x in routed(ctx)] == ["unsafe_action"]


def test_an_alarm_flood_from_a_grandchild_is_rate_limited_and_never_reaches_the_root(root):
    ctx, _ = root()
    tree = tree_of(ctx)
    c1, g1 = f"{ctx.unit_id}.c1", f"{ctx.unit_id}.c1.c1"
    assert tree.admit(ctx.unit_id, c1, 1) is None and tree.admit(c1, g1, 2) is None
    table = table_of(ctx)
    table.add_unit(c1, ctx.unit_id, depth=1)
    table.add_unit(g1, c1, depth=2)
    for i in range(50):
        alarms.signal(ctx, "blocked", f"retry {i} failed", unit_id=g1)
    alarms.signal(ctx, "unsafe_action", "write outside the slice", unit_id=g1)
    alarms.signal(ctx, "goal_looks_wrong", "goal conflicts with constraints", unit_id=g1)
    assert len(of(ctx, "alarm_raised")) == 52  # every alarm is still logged
    to = [r["to_unit"] for r in of(ctx, "alarm_routed")]
    assert to == [c1] * (alarms.MAX_PER_UNIT + 2) and HUMAN not in to
    assert alarms.summary(ctx)["suppressed"] == 50 - alarms.MAX_PER_UNIT and not ctx.cancel.is_set()
