import json
from dataclasses import replace
from threading import Event

import pytest

from kernel import alarms, config, mode, unit_runner
from kernel.functions import HUMAN, table_of
from kernel.ledger import Ledger
from kernel.org import Unfolding
from kernel.tree import tree_of
from kernel.unit import UnitStatus
from log.events import read_events
from sandbox.manager import LocalExecutor
from tests.delegate_fakes import CHARTER, GOAL, FakeEngine, default_handlers, honest_task_worker, task_of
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
        assert alarms.pending(ctx) and not ctx.cancel.is_set() and not events(ctx, "alarm_resolved")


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
def test_root_goal_alarm_drains_in_flight_work_and_resumes_from_saved_charter(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "guard_roots", lambda: [])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda path: None)

    in_flight, paused = Event(), Event()
    killed = []
    ask_human, kill_all = alarms.ask_human, LocalExecutor.kill_all

    def ask(*args, **kwargs):
        ask_human(*args, **kwargs)
        paused.set()

    def kill(executor):
        killed.append(executor)
        return kill_all(executor)

    work = honest_task_worker()

    def task(spec, n, emit):
        tid = task_of(spec.prompt)
        if tid == "T2":
            in_flight.set()
            assert paused.wait(10), "the run never paused"
        elif tid == "T1" and not paused.is_set():
            assert in_flight.wait(10), "the sibling call never started"
            return {"status": "need_help", "summary": "Wrong goal",
                    "alarm": {"type": "goal_looks_wrong", "why": "Should these modules still be built?"}}
        elif tid == "T1":
            assert "Continue building the modules." in spec.prompt
        return work(spec, n, emit)

    monkeypatch.setattr(alarms, "ask_human", ask)
    monkeypatch.setattr(LocalExecutor, "kill_all", kill)
    engine = FakeEngine(config.LOGS, default_handlers(task_result=task))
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
    assert "cancel_propagated" not in types and "alarm_resolved" not in types and not killed
    assert not engine.counts.get("review")
    assert sorted(engine.starts) == ["T1", "T2"]
    assert state["checkpoint"]["delegate"]["done"] == ["T2"]
    assert (run_dir / "paused_work" / "kit" / "text.py").is_file()
    events_before_answer = read_events(log_path)
    ask_index = next(i for i, e in enumerate(events_before_answer) if e.type == "alarm_routed")
    assert any(e.type == "call_finished" and e.task_id == "T2" for e in events_before_answer[ask_index:])

    resumed = unit_runner.answer_unit(outcome.run_id, "Continue building the modules.")
    assert resumed.status == UnitStatus.done, resumed.detail
    assert engine.counts["charter"] == engine.counts["plan"] == 1
    assert engine.starts.count("T2") == 1 and engine.starts[-2:] == ["T1", "T3"]
    assert (run_dir / "final" / "kit" / "text.py").is_file()
    assert any(e.type == "alarm_resolved" and e.data["by"] == HUMAN for e in read_events(log_path))


@pytest.mark.slow
def test_unfold_pause_keeps_merged_child_results(tmp_path, monkeypatch):
    from tests.stage3_fakes import DUO_GOAL, duo_charter, duo_handlers, duo_part, duo_worker
    from tests.stage4_fakes import deep_config

    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "guard_roots", lambda: [])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda path: None)
    deep_config(monkeypatch)
    run = {}
    merged = Event()
    parts = []
    drive, write = unit_runner._drive, duo_worker()

    def track(ctx):
        run["ctx"] = ctx
        return drive(ctx)

    def on_event(event):
        if event.type == "merge_done" and event.data.get("unit_id") == f"{run['ctx'].unit_id}.c2":
            merged.set()

    def worker(spec, n, emit):
        part = duo_part(spec.prompt)
        if part == "calc" and part not in parts:
            assert merged.wait(30), "the words child never merged"
            alarms.ask_human(run["ctx"], "Continue with the calc child?", source="alarm")
        parts.append(part)
        return write(spec, n, emit)

    engine = FakeEngine(config.LOGS, duo_handlers(charter=lambda *args: duo_charter().model_dump(),
                                                  worker_result=worker))
    monkeypatch.setattr(unit_runner, "_drive", track)
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: engine)
    out = unit_runner.run_unit(goal=DUO_GOAL, mode="unfold", check=False, listener=on_event)
    assert out.status == UnitStatus.needs_human, out.detail
    assert not run["ctx"].cancel.is_set()
    run_dir = config.RUNS / out.run_id
    checkpoint = json.loads((run_dir / "unit.json").read_text(encoding="utf-8"))["checkpoint"]
    assert checkpoint["unfold"]["completed"] == {"c2": True}

    resumed = unit_runner.answer_unit(out.run_id, "Continue with calc.")
    assert resumed.status == UnitStatus.done, resumed.detail
    assert engine.counts["charter"] == engine.counts["registry"] == 1
    assert parts.count("words") == 1 and parts.count("calc") == 2
    assert (run_dir / "final" / "words" / "text.py").is_file()
