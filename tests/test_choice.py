"""One mode offline (docs/one_mode_plan.md): every unit's agent chooses its tool, the kernel checks
the choice against the hard limits, refuses, takes a re-choice, falls back. Fake engine only.

The fake chooser is the `choose` handler (tests/delegate_fakes.py): `rule_chooser` (the default) follows
the kernel's rule of thumb; `chooser(*answers)` scripts the first answers (a tool name or a full dict)."""

from __future__ import annotations

import pytest

from kernel import config, unit_runner
from kernel.unit import UnitStatus
from log.events import read_events
from tests.delegate_fakes import GOAL, FakeEngine, chooser, default_handlers
from tests.stage3_fakes import DUO_FILES, duo_charter, duo_handlers, root  # noqa: F401


@pytest.fixture
def env(tmp_path, monkeypatch):
    """go(handlers, mode="auto") -> (outcome, events, engine): a whole run of the kit goal."""
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    watched = tmp_path / "watched"
    watched.mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [watched])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    monkeypatch.setattr(unit_runner.versions, "project_commit", lambda: {"commit": None, "dirty": True})
    engines = []

    def go(handlers=None, mode="auto", **kw):
        eng = FakeEngine(config.LOGS, handlers or default_handlers())
        engines.append(eng)
        monkeypatch.setattr(unit_runner, "make_engine", lambda name: eng)
        out = unit_runner.run_unit(goal=GOAL, mode=mode, **kw)
        return out, read_events(config.LOGS / f"{out.run_id}.events.jsonl"), eng
    return go


def of(events, type_, unit_id=None):
    return [e.data for e in events if e.type == type_ and (unit_id is None or e.unit_id == unit_id)]


def whole_duo(spec, n, emit):
    """A root that works itself writes both parts (the duo worker writes only a child's part)."""
    from pathlib import Path

    from tests.delegate_fakes import write_files
    for files in DUO_FILES.values():
        write_files(Path(spec.workdir), files)
    return {"status": "done", "summary": "both parts", "claims": ["did it"]}


def _divide(ctx, charter=None):
    from kernel.unit_runner import after_charter
    charter = charter or duo_charter()
    ctx.options["goal"] = charter.goal
    try:
        return after_charter(ctx, charter)
    finally:
        assert not ctx.ledger.reserved, ctx.ledger.reserved
        assert ctx.ledger.spent_usd <= ctx.ledger.budget_usd + 1e-9


# --- each tool runs its machinery ------------------------------------------------------------

def test_work_myself_runs_one_worker_and_both_events_carry_their_s_tag(env):
    out, events, eng = env(default_handlers(choose=chooser("work_myself")))
    assert out.status == UnitStatus.done, out.detail
    choice, checked = of(events, "unit_choice")[0], of(events, "unit_choice_checked")[0]
    assert choice["s"] == "S3" and checked["s"] == "S5"
    assert (choice["tool"], choice["when"], choice["attempt"], choice["forced"]) == ("work_myself", "start", 1, False)
    assert choice["by"] == choice["unit_id"] and set(choice["evidence"]) >= {"inputs", "candidates"}
    assert checked["accepted"] and checked["next"] == "proceed" and checked["refused"] is None
    assert all({"rule", "passed", "detail", "hard"} <= set(r) for r in checked["rules"])
    assert "plan" not in eng.counts and eng.counts["worker_result"] == 1
    mode = of(events, "work_mode_chosen")[0]
    assert mode["mode"] == "execute" and mode["tool"] == "work_myself"
    header = next(e.data["header"] for e in events if e.type == "run_started")
    assert header["work_mode_requested"] == "agent"
    spec = next(s for s in eng.specs if s.json_schema["title"] == "choose")
    assert spec.model == "haiku" and "RULE OF THUMB: work_myself" in spec.prompt
    assert "work_myself is always allowed" in spec.prompt


@pytest.mark.slow  # a full delegate run
def test_hand_out_on_a_small_job_plans_and_runs_parallel_tasks(env):
    """The agent may overrule the rule of thumb (small job: work_myself); the kernel still checks the plan."""
    out, events, eng = env(default_handlers(choose=chooser("hand_out")))
    assert out.status == UnitStatus.done, out.detail
    checked = of(events, "unit_choice_checked")[0]
    assert checked["accepted"] and checked["tasks"] == 3
    assert {r["rule"]: r["passed"] for r in checked["rules"]}["parallel parts"] is True
    assert eng.counts["plan"] == 1 and len(of(events, "task_started")) == 3
    assert of(events, "work_mode_chosen")[0]["mode"] == "delegate"


def test_divide_builds_children_from_the_evaluators_grouping_with_the_agents_titles(root):
    titles = [{"title": "calculator"}, {"title": "slugs"}]
    ctx, eng = root(duo_handlers(choose=chooser({"tool": "divide", "parts": titles, "reason": "two parts"})),
                    budget=3.0)
    status, detail, *_ = _divide(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    checked = of(ev, "unit_choice_checked", ctx.unit_id)[0]
    assert checked["accepted"] and [p["title"] for p in checked["parts"]] == ["calculator", "slugs"]
    hard = [r for r in checked["rules"] if r["hard"]]
    assert hard and all(r["passed"] for r in hard), [r for r in hard if not r["passed"]]
    assert any(not r["hard"] for r in checked["rules"])  # the soft rules are shown, never binding
    made = of(ev, "unit_created")
    assert [m["title"] for m in made] == ["calculator", "slugs"]
    # the small job had no activity model until divide was chosen: the kernel modelled it then
    assert eng.counts["activities"] == 1
    # children are full units with the same tools: each chose for itself (the rule of thumb: work_myself)
    for cid in ("c1", "c2"):
        kid = of(ev, "unit_choice", f"{ctx.unit_id}.{cid}")
        assert kid and kid[0]["tool"] == "work_myself"
    assert of(ev, "unfold_decision", ctx.unit_id)[0]["chosen"] == "unfold"
    assert (ctx.sandbox.work / "calc/ops.py").is_file() and (ctx.sandbox.work / "words/text.py").is_file()


def test_ask_for_help_pauses_with_the_agents_question_and_the_answer_comes_back(env):
    ask = {"tool": "ask_for_help", "reason": "the goal names no currency", "question": "Which currency?"}
    out, events, eng = env(default_handlers(choose=chooser(ask)))
    assert out.status == UnitStatus.needs_human
    nh = of(events, "needs_human")[-1]
    assert nh["asked_by"] == "chooser" and nh["questions"][0]["question"] == "Which currency?"
    assert "worker_result" not in eng.counts
    out2 = unit_runner.answer_unit(out.run_id, "Rupees.")
    assert out2.status == UnitStatus.done, out2.detail
    second = [s for s in eng.specs if s.json_schema["title"] == "choose"][-1]
    assert "Rupees." in second.prompt  # the unit chooses again, with the answer
    events = read_events(config.LOGS / f"{out.run_id}.events.jsonl")
    assert [c["tool"] for c in of(events, "unit_choice")] == ["ask_for_help", "work_myself"]


def test_raise_alarm_signals_through_the_alarm_channel_then_the_unit_chooses_again(env):
    alarm = {"tool": "raise_alarm", "reason": "r", "alarm": {"type": "blocked", "why": "the spec names no format"}}
    out, events, eng = env(default_handlers(choose=chooser(alarm, "work_myself")))
    assert out.status == UnitStatus.done, out.detail
    raised = of(events, "alarm_raised")[0]
    assert raised["type"] == "blocked" and raised["source"] == "chooser"
    checked = of(events, "unit_choice_checked")
    assert checked[0]["accepted"] and checked[0]["next"] == "re_choose"
    assert [c["tool"] for c in of(events, "unit_choice")] == ["raise_alarm", "work_myself"]


def test_an_unsafe_action_alarm_stops_the_unit(env):
    alarm = {"tool": "raise_alarm", "reason": "r", "alarm": {"type": "unsafe_action", "why": "it asks to wipe a disk"}}
    out, events, eng = env(default_handlers(choose=chooser(alarm)))
    assert out.status == UnitStatus.guard_blocked
    assert "worker_result" not in eng.counts


# --- the kernel's check: hard limits, re-choice, fallback ----------------------------------------

def test_divide_with_too_little_money_per_child_is_refused_and_the_agent_chooses_again(root):
    ctx, eng = root(duo_handlers(worker_result=whole_duo, choose=chooser("divide", "work_myself")), budget=1.0)  # $0.75 / 2 < $0.50
    status, detail, *_ = _divide(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    first, second = of(ev, "unit_choice_checked")
    assert not first["accepted"] and first["next"] == "re_choose" and "min budget per child" in first["refused"]
    rule = next(r for r in first["rules"] if r["rule"] == "min budget per child")
    assert rule["hard"] and not rule["passed"]
    assert second["accepted"] and second["attempt"] == 2 and second["tool"] == "work_myself"
    calls = [s for s in eng.specs if s.json_schema["title"] == "choose"]
    assert calls[1].resume_session == calls[0].call_id  # the re-choice continues the chooser's session
    assert "REFUSED divide" in calls[1].prompt and "min budget per child" in calls[1].prompt
    assert not of(ev, "unit_created")
    mode = of(ev, "work_mode_chosen")[0]
    assert mode["mode"] == "execute" and "refused before: divide" in mode["reason"]


def test_divide_at_the_depth_limit_is_refused_before_any_model_call(root):
    ctx, eng = root(duo_handlers(worker_result=whole_duo, choose=chooser("divide", "work_myself")), budget=3.0)
    ctx.may_unfold = False
    status, detail, *_ = _divide(ctx)
    assert status == UnitStatus.done, detail
    first = of(read_events(ctx.log.path), "unit_choice_checked")[0]
    assert not first["accepted"] and first["refused"].startswith("depth: may divide")
    assert "activities" not in eng.counts  # no activity model for a tool already out of reach
    evidence = of(read_events(ctx.log.path), "unit_choice")[0]["evidence"]
    assert any(o.startswith("divide: depth limit") for o in evidence["out_of_reach"])


def test_three_refusals_fall_back_to_work_myself_as_the_kernels_decision(root):
    ctx, eng = root(duo_handlers(worker_result=whole_duo, choose=chooser("divide", "divide", "divide")), budget=1.0)
    status, detail, *_ = _divide(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    checked = of(ev, "unit_choice_checked")
    assert [c["next"] for c in checked] == ["re_choose", "re_choose", "fallback", "proceed"]
    assert [c["accepted"] for c in checked] == [False, False, False, True]
    last = of(ev, "unit_choice")[-1]
    assert (last["by"], last["tool"], last["fallback"], last["attempt"]) == ("kernel", "work_myself", True, 4)
    assert eng.counts["choose"] == 3
    assert of(ev, "work_mode_chosen")[0]["reason"].startswith("fallback after divide refused")


def test_soft_rules_never_bind_the_agent(root, monkeypatch):
    """The evaluator's rule of thumb (all rules) may say no split; a divide that passes every HARD rule is accepted."""
    from kernel import mode as mode_mod
    monkeypatch.setattr(mode_mod, "BIG_SIZES", {"unknown"})  # a candidate: the evaluator runs up front
    seen = []

    def choose(spec, n, emit):
        seen.append(spec.prompt)
        return {"tool": "divide", "reason": "decoupled parts"}
    ctx, eng = root(duo_handlers(choose=choose), budget=3.0)
    status, detail, *_ = _divide(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    checked = of(ev, "unit_choice_checked", ctx.unit_id)[0]
    soft = [r for r in checked["rules"] if not r["hard"]]
    assert checked["accepted"] and any(not r["passed"] for r in soft)  # e.g. parent load below the breaking point
    prompt = seen[0]
    assert "breaking point 14" in prompt and "[HARD]" in prompt and "[advice]" in prompt
    assert "candidates" in prompt and "RULE OF THUMB: " in prompt


# --- the hidden debug flag -----------------------------------------------------------------------

def test_forced_divide_makes_no_choose_call_and_is_logged_forced(root):
    ctx, eng = root(duo_handlers(), budget=3.0)
    ctx.options["mode"] = "unfold"
    status, detail, *_ = _divide(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    choice = of(ev, "unit_choice", ctx.unit_id)[0]
    assert choice["forced"] and choice["tool"] == "divide" and choice["s"] == "S3"
    assert of(ev, "unit_choice_checked", ctx.unit_id)[0]["accepted"]
    assert len(of(ev, "unit_created")) == 2
    assert eng.counts["choose"] == 2  # only the children asked their agents; the root's tool was forced


def test_a_refused_forced_tool_falls_back_by_the_kernels_rule(env):
    from tests.delegate_fakes import task
    one = {"tasks": [task("T1", "all", ["kit/", "tests/"], "tests/test_kit.py", ["dc1", "dc2", "dc3"])],
           "interfaces": [], "layout": ""}
    out, events, eng = env(default_handlers(plan=lambda spec, n, emit: one), mode="delegate")
    assert out.status == UnitStatus.done, out.detail
    choices, checked = of(events, "unit_choice"), of(events, "unit_choice_checked")
    assert [(c["tool"], c["forced"], c["by"] == "kernel") for c in choices] == [
        ("hand_out", True, False), ("work_myself", False, True)]
    assert not checked[0]["accepted"] and "nothing to hand out in parallel" in checked[0]["refused"]
    assert "choose" not in eng.counts
    header = next(e.data["header"] for e in events if e.type == "run_started")
    assert header["work_mode_requested"] == "delegate"


def test_the_cli_hides_mode_and_the_api_ignores_it(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    import cli
    from ui.server import app as ui_app
    import re
    # rich may colour the help (CI runners force it): read the plain text
    help_text = re.sub(r"\x1b\[[0-9;]*m", "", CliRunner().invoke(cli.app, ["run", "--help"]).output)
    assert not re.search(r"--mode(?!l)", help_text) and "--engine" in help_text
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    (tmp_path / "logs").mkdir()
    ui_app._active.clear()
    seen = {}
    monkeypatch.setattr(unit_runner, "run_unit_with_retries", lambda *a, **kw: seen.update(kw))
    client = TestClient(ui_app.create_app())
    r = client.post("/api/runs", json={"goal": "build a thing", "mode": "unfold"})  # an old client
    assert r.status_code == 202
    for _ in range(100):
        if seen:
            break
        import time
        time.sleep(0.02)
    assert seen and "mode" not in seen
