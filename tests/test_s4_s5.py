import json

import pytest

from kernel import alarms, config, mode, protocol, restructure, s4, s5, unit_runner
from kernel.child import run_child
from kernel.functions import HUMAN, table_of
from kernel.org import Unfolding
from kernel.unit import UnitStatus
from log.events import read_events
from tests.delegate_fakes import GOAL, FakeEngine, default_handlers, honest_task_worker
from tests.stage3_fakes import DUO_GOAL, duo_charter, duo_handlers, kit_charter, root  # noqa: F401
from tests.test_child import spec
from tests.test_unfold import _run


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


@pytest.mark.parametrize(("action", "details", "can_trim"), [
    ("rescope", {"drop_done_checks": ["dc1"]}, True),
    ("rescope", {"drop_done_checks": ["dc1"]}, False),
    ("budget", {"budget_usd": 0.15}, True),
])
def test_parent_applies_the_childs_proposal_only_with_authority(root, monkeypatch, action, details, can_trim):
    ctx, _ = make(root, {"action": action, "why": "Adapt the assignment", "details": details})
    parent_charter = kit_charter()
    if not can_trim:
        parent_charter.decision_rights.never.append("change done checks")
        table_of(ctx).add_unit(ctx.unit_id, None, parent_charter)
    ctx.org = org = Unfolding(ctx, parent_charter, mode.Decision("unfold", "test", [], {}), None)
    child = spec()
    child.charter.done_checks = parent_charter.done_checks[:2]
    child.charter.budget.usd = child.usd
    org.specs[child.cid] = child
    uid = org.uid(child.cid)
    org.og.add(uid, parent=ctx.unit_id, depth=1, title=child.title, done_checks=["dc1", "dc2"])

    def propose(kid, charter):
        s4.missing_dependency(kid, charter, "input", "The upstream input is missing")
        return UnitStatus.done, None, True, [], [], 0, None

    monkeypatch.setattr(unit_runner, "after_charter", propose)
    result = run_child(ctx, child, live=org.live)
    assert result.status == UnitStatus.done, result.detail
    events = read_events(ctx.log.path)
    decisions = [e.data for e in events if e.type == "s5_decision" and e.data["subject"] == "proposal"]
    assert len(decisions) == 1 and decisions[0]["decision"] == ("accept" if can_trim else "refuse")
    assert decisions[0]["by"] == ctx.unit_id and decisions[0]["unit_id"] == uid
    if not can_trim:
        route, = [e.data for e in events if e.type == "function_routed"]
        assert route["function"] == "quality_bar" and route["to_unit"] == HUMAN and not route["allowed"]
        assert [d.id for d in child.charter.done_checks] == ["dc1", "dc2"] and not org.trimmed
    elif action == "rescope":
        assert [d.id for d in child.charter.done_checks] == ["dc2"]
        assert [d.id for d in parent_charter.done_checks] == ["dc1", "dc2", "dc3"]
        assert org.trimmed == {"dc1": child.cid}
    else:
        returned, = [e.data for e in events if e.type == "budget_returned"]
        assert returned["carved"] == child.charter.budget.usd == pytest.approx(0.95)
        assert returned["ledger"]["reserved_usd"] == pytest.approx(0.95)
        assert not ctx.ledger.reserved


def test_resplit_runs_a_new_child_assignment(root, monkeypatch):
    from tests.stage4_fakes import tri_charter, tri_handlers

    ctx, _ = root(tri_handlers(s4_proposal=lambda *args: {
        "action": "resplit", "why": "Re-evaluate the calculation work", "details": {"note": "Reassess the split."},
    }), budget=8.0)
    run = unit_runner.after_charter

    def propose(kid, charter):
        if kid.unit_id == f"{ctx.unit_id}.c1" and ctx.org.specs["c1"].attempt == 1:
            s4.missing_dependency(kid, charter, "input", "The upstream input is missing")
            kid.options["mode"] = "execute"
        return run(kid, charter)

    monkeypatch.setattr(unit_runner, "after_charter", propose)
    status, detail, *_ = _run(ctx, tri_charter())
    assert status == UnitStatus.done, detail
    trace = read_events(ctx.log.path)
    uid = f"{ctx.unit_id}.c1"
    decision, = [e for e in trace if e.type == "s5_decision" and e.data["subject"] == "proposal"]
    applied, = [e for e in trace if e.type == "restructure_applied"]
    assert decision.data["decision"] == "accept" and applied.data["op"] == "split"
    assert applied.data["unit_id"] == uid and applied.data["reason"] == "Reassess the split."
    assignments = {e.data["unit_id"]: e.seq for e in trace if e.type == "unit_created"}
    assert assignments[uid] < applied.seq < decision.seq
    assert all(decision.seq < assignments[f"{uid}.{cid}"] for cid in ("c1", "c2"))


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_recharter_answer_survives_the_run_pause(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "guard_roots", lambda: [])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda path: None)
    engine = FakeEngine(config.LOGS, duo_handlers(charter=lambda *args: duo_charter().model_dump()))
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: engine)
    run_children = Unfolding._run_children
    revised_goal = DUO_GOAL + " Keep both packages small."
    proposed = []

    def ask_before_running(org, specs, pool):
        if not proposed:
            plan = restructure.recharter(org.og.to_json(), org.ctx.unit_id, {"goal": revised_goal})
            proposed.append(plan)
            assert not protocol.submit(org.ctx, plan)
        return run_children(org, specs, pool)

    monkeypatch.setattr(Unfolding, "_run_children", ask_before_running)
    paused = unit_runner.run_unit(goal=DUO_GOAL, mode="unfold", check=False)
    assert paused.status == UnitStatus.needs_human, paused.detail
    run_dir = config.RUNS / paused.run_id
    state = json.loads((run_dir / "unit.json").read_text(encoding="utf-8"))
    [question] = state["questions"]
    [plan] = proposed
    assert question["plan_id"] == plan.id and question["plan"] == plan.as_dict()

    completed = unit_runner.answer_unit(paused.run_id, answer)
    assert completed.status == UnitStatus.done, completed.detail
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    events = read_events(config.LOGS / f"{paused.run_id}.events.jsonl")
    decisions = [e for e in events if e.data.get("plan_id") == plan.id]
    if answer == "yes":
        assert report["charter"]["goal"] == revised_goal
        assert decisions[-1].type == "restructure_applied" and decisions[-1].data["approved_by"] == "human"
    else:
        assert report["charter"]["goal"] == DUO_GOAL
        assert decisions[-1].type == "restructure_checked" and decisions[-1].data["rule"] == "human_refused"
        assert decisions[-1].data["passed"] is False


@pytest.mark.parametrize("entry", ["cli", "api"])
def test_requirement_received_during_run_triggers_s4_and_s5(tmp_path, monkeypatch, entry):
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "guard_roots", lambda: [])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda path: None)
    requirement = "Check the empty input too."
    build = honest_task_worker()

    def worker(spec, n, emit):
        if n == 0 and entry == "cli":
            from typer.testing import CliRunner
            from cli import app
            response = CliRunner().invoke(app, ["require", spec.run_id, requirement])
            assert response.exit_code == 0, response.output
        elif n == 0:
            from fastapi.testclient import TestClient
            from ui.server.app import create_app
            with TestClient(create_app()) as client:
                response = client.post(f"/api/runs/{spec.run_id}/requirements", json={"text": requirement})
                assert response.status_code == 202, response.text
        return build(spec, n, emit)

    engine = FakeEngine(config.LOGS, default_handlers(task_result=worker, s4_proposal=lambda *a: PROPOSAL))
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: engine)
    result = unit_runner.run_unit(goal=GOAL, mode="delegate", check=False)
    assert result.status == UnitStatus.done, result.detail
    trace = read_events(config.LOGS / f"{result.run_id}.events.jsonl")
    trigger, = [e for e in trace if e.type == "s4_triggered"]
    decision, = [e for e in trace if e.type == "s5_decision"]
    assert trigger.data["trigger"] == "requirement_change" and trigger.data["events"] == [{"text": requirement}]
    assert trigger.seq < decision.seq and decision.data["decision"] == "accept"
