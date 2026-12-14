import json

import pytest

from kernel import alarms, config, s4, s5, unit_runner
from log.events import read_events
from tests.delegate_fakes import default_handlers
from tests.stage3_fakes import kit_charter, root  # noqa: F401


PROPOSAL = {"action": "change_approach", "why": "The current approach is stuck.",
            "details": {"note": "Check the boundary input first."}}
FAILED = [{"name": "done_checks", "passed": False, "detail": "boundary case fails"}]


def make(root, proposal=None):
    return root(default_handlers(s4_proposal=lambda *args: proposal or PROPOSAL))


@pytest.mark.parametrize("trigger", ["audit_failures", "proposal_rejected", "missing_dependency", "requirement_change"])
def test_each_trigger_calls_s4_once(root, trigger):
    ctx, engine = make(root)
    charter = kit_charter()
    if trigger == "audit_failures":
        assert not s4.audit_feedback(ctx, charter, False, FAILED, [])
        assert s4.audit_feedback(ctx, charter, False, FAILED, [])
        assert not s4.audit_feedback(ctx, charter, False, FAILED, [])
    elif trigger == "proposal_rejected":
        assert not s4.interface_feedback(ctx, charter, "slug", False, "fixed signature", missing=False)
        assert s4.interface_feedback(ctx, charter, "slug", False, "fixed signature", missing=False)
        assert not s4.interface_feedback(ctx, charter, "slug", False, "fixed signature", missing=False)
    elif trigger == "missing_dependency":
        assert s4.interface_feedback(ctx, charter, "parser", False, "absent from registry", missing=True)
        assert not s4.interface_feedback(ctx, charter, "parser", False, "absent from registry", missing=True)
    else:
        s4.enqueue_requirement_change(ctx, "Check the empty input too.")
        s4.requirements(ctx, charter)
        s4.requirements(ctx, charter)
        assert ctx.notes == ["S4 advice accepted by S5: Check the boundary input first."]
    assert engine.counts["s4_proposal"] == 1
    call, = engine.specs
    assert call.model == "sonnet"
    inputs = json.loads(call.prompt)
    assert inputs["charter"]["goal"] == charter.goal and inputs["trigger"] == trigger
    assert inputs["report"] and inputs["events"] and inputs["registry"] == []
    events = read_events(ctx.log.path)
    assert [e.data["trigger"] for e in events if e.type == "s4_triggered"] == [trigger]
    assert [e.data["n"] for e in events if e.type == "s4_proposal"] == [1]


def test_no_trigger_means_no_s4_call(root):
    ctx, engine = make(root)
    charter = kit_charter()
    s4.requirements(ctx, charter)
    s4.audit_feedback(ctx, charter, True, [], [])
    s4.audit_feedback(ctx, charter, False, FAILED, [])
    s4.interface_feedback(ctx, charter, "slug", True, "accepted", missing=False)
    s4.interface_feedback(ctx, charter, "slug", False, "one rejection", missing=False)
    assert not engine.specs


def test_proposal_bound_is_per_unit_across_resume(root, monkeypatch):
    ctx, engine = make(root)
    charter = kit_charter()
    settings = config.load_engines()
    monkeypatch.setattr(config, "load_engines", lambda: {**settings, "s4": {"max_proposals_per_unit": 1}})
    assert s4.missing_dependency(ctx, charter, "first", "missing")
    assert not s4.missing_dependency(ctx, charter, "second", "missing")
    ctx.tree = None
    s4.enqueue_requirement_change(ctx, "Third trigger")
    s4.requirements(ctx, charter)
    assert engine.counts["s4_proposal"] == 1


@pytest.mark.parametrize(("details", "decision", "rule"), [
    ({"paths": ["kit/text.py"], "budget_usd": 0.1}, "accept", "inside_charter"),
    ({"paths": ["kit/"]}, "refuse", "scope"),
    ({"budget_usd": 9.0}, "refuse", "budget"),
    ({"loosen_constraints": ["change package layout"]}, "human", "preserve_charter"),
    ({"drop_done_checks": ["dc1"]}, "human", "preserve_charter"),
    ({"goal": "Build an unrelated application"}, "human", "original_goal"),
])
def test_s5_proposal_rules(root, details, decision, rule):
    ctx, _ = root()
    ctx.owns = ["kit/text.py"]
    proposal = s5.Proposal.model_validate({**PROPOSAL, "details": details})
    assert s5.arbitrate(ctx, kit_charter(), proposal) == decision
    logged, = [e.data for e in read_events(ctx.log.path) if e.type == "s5_decision"]
    assert logged["rule"] == rule and logged["subject"] == "proposal"


def test_s5_routes_goal_change_from_s4_to_human(root):
    ctx, _ = make(root, {**PROPOSAL, "details": {"goal": "Use a different language"}})
    charter = kit_charter()
    s4.enqueue_requirement_change(ctx, "Change the deliverable")
    with pytest.raises(unit_runner.NeedsHuman) as pause:
        s4.requirements(ctx, charter)
    assert pause.value.paused is None
    assert pause.value.questions[0]["source"] == "s5" and not ctx.cancel.is_set() and alarms.pending(ctx)


def test_child_charter_sources_must_trace_to_the_original_goal(root):
    ctx, _ = root()
    charter = kit_charter()
    source = charter.done_checks[0].source_trace
    assert s5.check_charter(ctx, "child", charter, [source])
    charter.goal += "\nUnrelated request to build a mobile game."
    assert not s5.check_charter(ctx, "child", charter, ["build a mobile game"])


def test_accepted_s4_advice_reaches_the_next_work_call(root, monkeypatch):
    ctx, engine = make(root)
    ctx.options["mode"] = "execute"
    monkeypatch.setattr(unit_runner, "_audit",
                        lambda ctx, charter, round_: (round_ == 2, FAILED if round_ < 2 else [], []))
    result = unit_runner.after_charter(ctx, kit_charter())
    assert result[0].value == "done"
    work = [spec for spec in engine.specs if spec.json_schema["title"] == "worker_result"]
    assert "Check the boundary input first." not in work[1].prompt
    assert "Check the boundary input first." in work[2].prompt
