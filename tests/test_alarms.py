import json

import pytest

from kernel import alarms, config, unit_runner
from kernel.functions import HUMAN, table_of
from kernel.tree import tree_of
from kernel.unit import UnitStatus
from log.events import read_events
from tests.delegate_fakes import CHARTER, GOAL, FakeEngine, default_handlers
from tests.stage3_fakes import root  # noqa: F401


def events(ctx, kind):
    return [event.data for event in read_events(ctx.log.path) if event.type == kind]


@pytest.mark.parametrize(("kind", "target", "level", "rule"), [
    ("blocked", "parent", 1, "alarm_handling"),
    ("unsafe_action", "parent", 1, "alarm_handling"),
    ("budget_exhausted", "parent", 1, "alarm_handling"),
    ("goal_looks_wrong", HUMAN, HUMAN, "goal_change"),
])
def test_alarm_reaches_lowest_authority(root, monkeypatch, kind, target, level, rule):
    ctx, _ = root()
    tree = tree_of(ctx)
    parent, child = f"{ctx.unit_id}.c1", f"{ctx.unit_id}.c1.c1"
    assert tree.admit(ctx.unit_id, parent, 1) is None
    assert tree.admit(parent, child, 2) is None
    table = table_of(ctx)
    default_rights = table.default_rights

    def rights(parent_id, depth, may_unfold, charter=None):
        row = default_rights(parent_id, depth, may_unfold, charter)
        return {**row, "alarm_handling": "propose" if depth == 2 else "decide"}

    monkeypatch.setattr(table, "default_rights", rights)
    table.add_unit(parent, ctx.unit_id, depth=1)
    table.add_unit(child, parent, depth=2)
    alarms.signal(ctx, kind, "A condition needs attention", unit_id=child)

    raised, = events(ctx, "alarm_raised")
    routed, = events(ctx, "alarm_routed")
    assert raised["unit_id"] == child
    assert routed == {"alarm_id": raised["alarm_id"], "to_unit": parent if target == "parent" else HUMAN,
                      "level": level, "rule": rule}
    if target == HUMAN:
        assert ctx.cancel.is_set()
        assert not events(ctx, "alarm_resolved")
    else:
        resolved, = events(ctx, "alarm_resolved")
        assert resolved["by"] == parent


def test_alarm_flood_is_counted_but_only_initial_alarms_are_routed(root):
    ctx, _ = root()
    for _ in range(10):
        alarms.signal(ctx, "blocked", "Repeated failure")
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
