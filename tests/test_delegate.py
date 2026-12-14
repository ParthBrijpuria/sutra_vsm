"""Stage 2 offline tests: delegate mode with a fake engine (no quota used)."""

from __future__ import annotations

import json

import pytest

from kernel import config, plan as plan_mod, unit_runner
from kernel.charter import Charter
from kernel.unit import UnitStatus
from log.events import read_events
from log.units import fold_unit

from tests.delegate_fakes import CHARTER, GOAL, FakeEngine, default_handlers, good_plan, task


def charter_obj() -> Charter:
    return Charter.model_validate({**CHARTER, "goal": GOAL, "budget": {},
                                   "done_checks": [{**d, "id": f"dc{i + 1}"} for i, d in enumerate(CHARTER["done_checks"])]})


@pytest.fixture
def denv(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    watched = tmp_path / "watched"
    watched.mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [watched])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    monkeypatch.setattr(unit_runner.versions, "project_commit", lambda: {"commit": None, "dirty": True})

    def go(handlers: dict | None = None, mode: str = "delegate", cost: dict | None = None, **kw):
        eng = FakeEngine(config.LOGS, handlers or default_handlers(), cost)
        monkeypatch.setattr(unit_runner, "make_engine", lambda name: eng)
        out = unit_runner.run_unit(goal=GOAL, mode=mode, **kw)
        events = read_events(config.LOGS / f"{out.run_id}.events.jsonl")
        return out, events, eng
    go.watched = watched
    return go


def of(events, type_):
    return [e for e in events if e.type == type_]


# --- step 2: the plan, checked by code --------------------------------------------------

def test_a_good_plan_is_valid_and_has_width_two():
    plan = plan_mod.Plan.model_validate(good_plan())
    assert plan_mod.validate(plan, charter_obj()) == []
    tg = plan_mod.TaskGraph(plan)
    assert tg.width == 2 and tg.order() == ["T1", "T2", "T3"]


def broken(change) -> list[str]:
    p = good_plan()
    change(p)
    return plan_mod.validate(plan_mod.Plan.model_validate(p), charter_obj(), max_tasks=8)


@pytest.mark.parametrize("change, expect", [
    (lambda p: p["tasks"][1]["owns"].append("kit/money.py"), "T1 and T2 both own kit/money.py"),
    (lambda p: p["tasks"][1]["owns"].append("kit/"), "both own"),  # a folder overlaps the files under it
    (lambda p: p["tasks"][0]["depends_on"].append("T3"), "dependency cycle"),
    (lambda p: p["tasks"][0]["depends_on"].append("T9"), "depends on T9, which isn't a task"),
    (lambda p: p["tasks"][1].update(done_checks=[]), "no task covers: dc2"),
    (lambda p: p["tasks"][1]["done_checks"].append("dc7"), "covers dc7, which isn't a charter done check"),
    (lambda p: p["tasks"][1]["check"].update(test_file="tests/test_other.py"), "isn't in its owns"),
    (lambda p: p["tasks"][1]["check"].update(test_file="kit/text.py"), "test_*.py"),
    (lambda p: p["tasks"][2].update(depends_on=[]), "T3 uses to_money from T1 but doesn't depend on T1"),
    (lambda p: p["tasks"][1]["interfaces"]["provides"].append("to_money"), "one provider"),
    (lambda p: p["tasks"][0]["owns"].append("../escape.py"), "outside the folder"),
    (lambda p: p["tasks"][0]["owns"].append("kit/*.py"), "wildcards"),
    (lambda p: p["tasks"][0]["owns"].append("CLAUDE.md"), "protected"),
    (lambda p: p["tasks"].extend(task(f"X{i}", "x", [f"x{i}.py", f"tests/test_x{i}.py"], f"tests/test_x{i}.py",
                                      []) for i in range(6)), "9 tasks; at most 8"),
])
def test_bad_plans_are_caught_by_code(change, expect):
    errors = broken(change)
    assert any(expect in e for e in errors), errors


def test_taskgraph_json_is_networkx_node_link_with_statuses(tmp_path):
    tg = plan_mod.TaskGraph(plan_mod.Plan.model_validate(good_plan()), tmp_path / "taskgraph.json")
    tg.set("T1", "running", worker="W1")
    data = json.loads((tmp_path / "taskgraph.json").read_text())
    nodes = {n["id"]: n for n in data["graph"]["nodes"]}
    assert nodes["T1"]["status"] == "running" and nodes["T1"]["worker"] == "W1" and nodes["T2"]["status"] == "pending"
    assert {(e["source"], e["target"]) for e in data["graph"]["edges"]} == {("T1", "T3")}
    assert data["width"] == 2


def test_planner_gets_one_repair_call(denv):
    bad = good_plan()
    bad["tasks"][1]["owns"].append("kit/money.py")
    plans = [bad, good_plan()]
    out, events, eng = denv(default_handlers(plan=lambda spec, n, emit: plans[n]))
    proposed = of(events, "plan_proposed")
    assert [p.data["round"] for p in proposed] == [0, 1]
    assert proposed[0].data["errors"] and proposed[1].data["errors"] == []
    plan_calls = [s for s in eng.specs if s.json_schema["title"] == "plan"]
    assert plan_calls[1].resume_session == plan_calls[0].call_id  # the repair continues the planner's session
    assert "both own kit/money.py" in plan_calls[1].prompt
    assert of(events, "plan_accepted")[0].data["taskgraph"]["width"] == 2
    assert (config.RUNS / out.run_id / "taskgraph.json").exists()


def test_a_plan_still_invalid_after_repair_falls_back_to_execute(denv):
    bad = good_plan()
    bad["tasks"][0]["depends_on"].append("T3")
    out, events, eng = denv(default_handlers(plan=lambda spec, n, emit: bad))
    assert eng.counts["plan"] == 2
    chosen = of(events, "work_mode_chosen")[0].data
    assert chosen["mode"] == "execute" and "no valid plan" in chosen["reason"] and "cycle" in chosen["reason"]
    assert out.status == UnitStatus.done  # one worker did the job instead


def test_auto_executes_a_small_goal_without_a_planner_call(denv):
    out, events, eng = denv(mode="auto")
    assert "plan" not in eng.counts
    assert of(events, "work_mode_chosen")[0].data["mode"] == "execute"


def test_auto_executes_when_the_planner_finds_one_task(denv, monkeypatch):
    one = {"tasks": [task("T1", "all", ["kit/", "tests/"], "tests/test_kit.py", ["dc1", "dc2", "dc3"])],
           "interfaces": [], "layout": ""}
    monkeypatch.setattr(unit_runner.mode_mod, "BIG_SIZES", {"unknown"})  # make the goal a candidate
    out, events, eng = denv(default_handlers(plan=lambda spec, n, emit: one), mode="auto")
    chosen = of(events, "work_mode_chosen")[0].data
    assert chosen["mode"] == "execute" and "no parallel parts" in chosen["reason"]
    assert chosen["inputs"]["graph_width"] == 1
