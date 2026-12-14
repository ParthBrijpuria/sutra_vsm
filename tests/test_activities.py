"""Stage 3, step 2: the activity graph, checked by code (one repair, then a clear failure)."""

from __future__ import annotations

import json

import pytest

from kernel import activities as act_mod
from log.events import read_events
from tests.delegate_fakes import default_handlers
from tests.stage3_fakes import act, kit_activities, kit_charter, root  # noqa: F401  (fixture)


def check(data):
    return act_mod.validate(act_mod.ActivityGraph.model_validate(data), kit_charter())


def test_the_kit_activities_are_valid():
    assert check(kit_activities()) == []


@pytest.mark.parametrize("change, expect", [
    (lambda d: d["activities"][0]["depends_on"].append("A3"), "dependency cycle"),
    (lambda d: d["activities"][1].update(done_checks=[]), "no activity delivers: dc2"),
    (lambda d: d["activities"][1].update(source_trace="a nice dashboard with charts"), "doesn't trace to the goal"),
    (lambda d: d["activities"][1].update(done_checks=["dc9"]), "dc9, which isn't a charter done check"),
    (lambda d: d["activities"][1].update(touches=["../outside.py"]), "goes outside"),
    (lambda d: d["activities"][2].update(depends_on=["A9"]), "A9, which isn't another activity"),
])
def test_bad_activity_graphs_are_caught(change, expect):
    data = kit_activities()
    change(data)
    assert any(expect in e for e in check(data)), check(data)


def test_one_repair_then_accepted(root):
    bad = kit_activities()
    bad["activities"][1]["done_checks"] = []
    answers = [bad, kit_activities()]
    ctx, eng = root(default_handlers(activities=lambda spec, n, emit: answers[n]))
    ag, why = act_mod.model(ctx, kit_charter())
    assert why is None and [a.id for a in ag.activities] == ["A1", "A2", "A3"]
    calls = [s for s in eng.specs if s.json_schema["title"] == "activities"]
    assert len(calls) == 2 and calls[1].resume_session == calls[0].call_id  # the repair resumes the session
    assert json.loads((ctx.run_dir / "activities.json").read_text())["activities"][2]["depends_on"] == ["A1"]
    ev = [e.type for e in read_events(ctx.log.path)]
    assert ev.count("activities_proposed") == 2 and "activities_accepted" in ev


def test_still_invalid_after_one_repair_fails_clearly(root):
    bad = kit_activities()
    bad["activities"][0]["depends_on"] = ["A3"]
    ctx, eng = root(default_handlers(activities=lambda spec, n, emit: bad))
    ag, why = act_mod.model(ctx, kit_charter())
    assert ag is None and "cycle" in why
    assert len([s for s in eng.specs if s.json_schema["title"] == "activities"]) == 2
    assert not (ctx.run_dir / "activities.json").exists()
