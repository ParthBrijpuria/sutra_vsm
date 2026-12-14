import json
from dataclasses import replace

import pytest

from kernel import alarms, config, mode, unit_runner
from kernel.functions import HUMAN, table_of
from kernel.ledger import Ledger
from kernel.org import Unfolding
from kernel.tree import tree_of
from kernel.unit import UnitStatus
from log.events import read_events
from tests.delegate_fakes import CHARTER, GOAL, FakeEngine, default_handlers
from tests.stage3_fakes import duo_handlers, duo_part, duo_worker, kit_charter, root  # noqa: F401
from tests.test_unfold import _run


def events(ctx, kind):
    return [event.data for event in read_events(ctx.log.path) if event.type == kind]


@pytest.mark.parametrize("kind", alarms.TYPES)
def test_alarm_reaches_lowest_authority(root, monkeypatch, kind):
    ctx, _ = root()
    tree = tree_of(ctx)
    parent, child = f"{ctx.unit_id}.c1", f"{ctx.unit_id}.c1.c1"
    assert tree.admit(ctx.unit_id, parent, 1) is None
    assert tree.admit(parent, child, 2) is None
    table = table_of(ctx)
    default_rights = table.default_rights

    def rights(parent_id, depth, may_unfold, charter=None):
        row = default_rights(parent_id, depth, may_unfold, charter)
        proposes = depth == 2 or (depth == 1 and kind == "goal_looks_wrong")
        return {**row, "alarm_handling": "propose" if proposes else "decide"}

    monkeypatch.setattr(table, "default_rights", rights)
    table.add_unit(parent, ctx.unit_id, depth=1)
    table.add_unit(child, parent, depth=2)
    alarms.signal(ctx, kind, "A condition needs attention", unit_id=child)

    raised, = events(ctx, "alarm_raised")
    routed, = events(ctx, "alarm_routed")
    assert raised["unit_id"] == child
    assert routed == {"alarm_id": raised["alarm_id"], "to_unit": parent, "level": 1, "rule": "alarm_handling"}
    assert not events(ctx, "alarm_resolved") and not ctx.cancel.is_set()
    owner = replace(ctx, unit_id=parent, parent_unit_id=ctx.unit_id, log=tree.log.for_unit(parent, ctx.unit_id))
    if kind == "goal_looks_wrong":
        alarms.poll(owner)
        assert events(ctx, "alarm_routed")[-1]["to_unit"] == HUMAN
        assert ctx.cancel.is_set() and not events(ctx, "alarm_resolved")


def test_nested_budget_alarm_is_escalated_when_the_owner_has_no_money(root):
    ctx, _ = root()
    tree = tree_of(ctx)
    parent, child = f"{ctx.unit_id}.c1", f"{ctx.unit_id}.c1.c1"
    table = table_of(ctx)
    for uid, above, depth in [(parent, ctx.unit_id, 1), (child, parent, 2)]:
        assert tree.admit(above, uid, depth) is None
        table.add_unit(uid, above, depth=depth)
    owner = replace(ctx, unit_id=parent, parent_unit_id=ctx.unit_id, depth=1, ledger=Ledger(0.5, 20, 100),
                    log=tree.log.for_unit(parent, ctx.unit_id))
    owner.ledger.add("spent", "work", 0.5, {}, 1)
    owner.org = Unfolding(owner, kit_charter(), mode.Decision("unfold", "test", [], {}), None)
    alarms.signal(owner, "budget_exhausted", "The child cannot start another call", unit_id=child)
    alarms.poll(owner, owner.org._handle_alarm)
    assert [(e["to_unit"], e["level"]) for e in events(ctx, "alarm_routed")] == [(parent, 1), (ctx.unit_id, 0)]
    assert not events(ctx, "alarm_resolved")
    alarms.poll(ctx)
    resolved, = events(ctx, "alarm_resolved")
    assert resolved["by"] == ctx.unit_id and resolved["action"] == "additional spending refused"


def test_parent_loop_resolves_child_alarm_after_acting(root):
    build = duo_worker()

    def worker(spec, n, emit):
        result = build(spec, n, emit)
        if duo_part(spec.prompt) == "calc":
            result["alarm"] = {"type": "blocked", "why": "The calculation needed recovery"}
        return result

    ctx, _ = root(duo_handlers(worker_result=worker), budget=3.0)
    assert _run(ctx)[0] == UnitStatus.done
    trace = read_events(ctx.log.path)
    alarm, = [e for e in trace if e.type == "alarm_raised"]
    merged, = [e for e in trace if e.type == "merge_done" and e.data["unit_id"] == alarm.unit_id]
    resolved, = [e for e in trace if e.type == "alarm_resolved"]
    assert alarm.seq < merged.seq < resolved.seq
    assert resolved.data == {"alarm_id": alarm.data["alarm_id"], "by": ctx.unit_id,
                             "action": "audited result merged"}


def test_alarm_flood_is_counted_but_only_initial_alarms_are_routed(root):
    ctx, _ = root()
    for _ in range(10):
        alarms.signal(ctx, "blocked", "Repeated failure")
    alarms.poll(ctx)
    assert len(events(ctx, "alarm_routed")) == alarms.MAX_PER_UNIT
    assert len(events(ctx, "alarm_resolved")) == alarms.MAX_PER_UNIT
    assert sum(e["suppressed"] for e in events(ctx, "alarm_raised")) == 10 - alarms.MAX_PER_UNIT
    counts = alarms.summary(ctx)
    assert counts["total"] == counts["by_type"]["blocked"] == 10
    assert counts["suppressed"] == 10 - alarms.MAX_PER_UNIT
    ctx.tree = None  # The resumed run also reads the earlier counters.
    alarms.signal(ctx, "blocked", "Still blocked")
    assert alarms.summary(ctx)["total"] == 11
    assert len(events(ctx, "alarm_routed")) == alarms.MAX_PER_UNIT


@pytest.mark.parametrize("kind", ["unsafe_action", "goal_looks_wrong"])
def test_safety_and_goal_alarms_are_never_suppressed(root, kind):
    ctx, _ = root()
    for _ in range(alarms.MAX_PER_UNIT + 2):
        alarms.signal(ctx, kind, "Needs attention")
    assert len(events(ctx, "alarm_routed")) == alarms.MAX_PER_UNIT + 2
    assert not any(e["suppressed"] for e in events(ctx, "alarm_raised"))


@pytest.mark.slow
def test_root_goal_alarm_pauses_delegate_and_answer_starts_from_charter(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "guard_roots", lambda: [])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda path: None)

    def charter(spec, n, emit):
        return CHARTER if n == 0 else {**CHARTER, "open_questions": [{"question": "Confirm the revised brief?"}]}

    engine = FakeEngine(config.LOGS, default_handlers(charter=charter, task_result=lambda *args: {
        "status": "need_help", "summary": "Wrong goal",
        "alarm": {"type": "goal_looks_wrong", "why": "Should these modules still be built?"},
    }))
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: engine)
    outcome = unit_runner.run_unit(goal=GOAL, mode="delegate", check=False)
    assert outcome.status == UnitStatus.needs_human, outcome.detail
    run_dir = config.RUNS / outcome.run_id
    state = json.loads((run_dir / "unit.json").read_text(encoding="utf-8"))
    assert state["paused"] is None and state["questions"][0]["source"] == "alarm"
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report["alarms"]["by_type"]["goal_looks_wrong"] >= 1
    log_path = config.LOGS / f"{outcome.run_id}.events.jsonl"
    types = [e.type for e in read_events(log_path)]
    assert types.count("needs_human") == 1
    assert "cancel_propagated" in types and "alarm_resolved" not in types
    assert not engine.counts.get("review")

    unit_runner.answer_unit(outcome.run_id, "Continue building the modules.")
    assert engine.counts["charter"] == 2
    assert any(e.type == "alarm_resolved" and e.data["by"] == HUMAN for e in read_events(log_path))
