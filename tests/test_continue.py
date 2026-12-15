"""Continue a stopped run from where it left off (fake engine only).

43ca9b27 stopped budget_short with 6 of 7 tasks done and no way to go on. A stop now keeps a
resume point; `continue_unit` runs only what wasn't finished, with more money if asked. A run
stopped by an older kernel is continued from a resume point rebuilt from its event log.
"""

from __future__ import annotations

import json

import pytest

from kernel import config, unit_runner
from kernel.unit import UnitStatus
from log.events import read_events

from tests.test_budget_short import of, review_hitting, shaped  # noqa: F401  (the fixture)


def _state(run_id):
    return json.loads((config.RUNS / run_id / "unit.json").read_text(encoding="utf-8"))


@pytest.mark.slow
def test_a_budget_short_run_continues_with_more_money_and_reruns_no_finished_task(shaped):
    out, events, eng = shaped(review_hitting("kit/text.py line 2"), turns=70)
    assert out.status == UnitStatus.budget_short
    st = _state(out.run_id)
    assert st["checkpoint"]["use_charter"] and st["checkpoint"]["delegate"]["done"]
    done_before = set(st["checkpoint"]["delegate"]["done"])
    started_before = len(of(events, "task_started"))
    plans_before = eng.counts.get("plan", 0)

    again = unit_runner.continue_unit(out.run_id, add_usd=2.0)
    assert again.status == UnitStatus.done, again.detail
    events = read_events(config.LOGS / f"{out.run_id}.events.jsonl")
    resumed = of(events, "run_resumed")[-1].data
    assert resumed["stopped"] == "budget_short" and resumed["unit"]["budget_usd"] == 4.0
    assert resumed["unit"]["budget_turns"] == 160  # turns grow with the money
    later = of(events, "task_started")[started_before:]
    assert not [e for e in later if e.data["kind"] == "task" and e.task_id in done_before]
    assert eng.counts.get("plan", 0) == plans_before  # no new plan, no new charter
    assert _state(out.run_id)["status"] == "done"


@pytest.mark.slow
def test_a_run_stopped_by_an_older_kernel_continues_from_its_event_log(shaped):
    out, _, _ = shaped(review_hitting("kit/text.py line 2"), turns=70)
    p = config.RUNS / out.run_id / "unit.json"
    st = _state(out.run_id)
    st["checkpoint"] = {}  # what 43ca9b27 saved
    p.write_text(json.dumps(st), encoding="utf-8")
    cp = unit_runner.rebuild_checkpoint(out.run_id)
    assert cp["use_charter"] and sorted(cp["delegate"]["done"]) == ["T1", "T2", "T3"]
    again = unit_runner.continue_unit(out.run_id, add_usd=2.0)
    assert again.status == UnitStatus.done, again.detail


def test_only_a_stopped_run_can_be_continued(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNS", tmp_path)
    (tmp_path / "r1").mkdir()
    (tmp_path / "r1" / "unit.json").write_text(json.dumps({"status": "done"}), encoding="utf-8")
    with pytest.raises(ValueError, match="only a stopped run"):
        unit_runner.continue_unit("r1")


@pytest.mark.slow
def test_a_run_the_human_stops_midway_continues_from_its_finished_tasks(tmp_path, monkeypatch):
    from kernel import tree as tree_mod
    from tests.delegate_fakes import GOAL, FakeEngine, default_handlers, honest_task_worker, task_of
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    watched = tmp_path / "watched"
    watched.mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [watched])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    monkeypatch.setattr(unit_runner.versions, "project_commit", lambda: {"commit": None, "dirty": True})
    honest = honest_task_worker()
    stop = {"armed": True}

    def task_worker(spec, n, emit):
        if task_of(spec.prompt) == "T3" and stop["armed"]:  # the Stop button, while T3 runs
            stop["armed"] = False
            with tree_mod._LIVE_LOCK:
                trees = list(tree_mod._LIVE.values())
            trees[0].cancel_all("human", "stopped from the workbench")
            return {"status": "failed", "summary": "killed", "extra_reads": [], "failure_cause": "other"}
        return honest(spec, n, emit)

    eng = FakeEngine(config.LOGS, default_handlers(task_result=task_worker))
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: eng)
    out = unit_runner.run_unit(goal=GOAL, mode="delegate")
    assert out.status == UnitStatus.cancelled, out.detail
    st = _state(out.run_id)
    assert "T3" not in st["checkpoint"]["delegate"]["done"] and "T1" in st["checkpoint"]["delegate"]["done"]
    n_before = len(read_events(config.LOGS / f"{out.run_id}.events.jsonl"))

    again = unit_runner.continue_unit(out.run_id)
    assert again.status == UnitStatus.done, again.detail
    later = read_events(config.LOGS / f"{out.run_id}.events.jsonl")[n_before:]
    rerun = sorted(e.task_id for e in of(later, "task_started") if e.data["kind"] == "task")
    assert rerun == ["T3"]  # only the unfinished task runs again
