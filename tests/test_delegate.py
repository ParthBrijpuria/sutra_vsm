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


@pytest.mark.slow  # a full delegate run: over 5 s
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
    # Stage 3: before the planner, the evaluator scored execute / delegate (no split: one area).
    # One mode: unfold_decision carries the FINAL tool's old name; the evaluator's pick is in its reason.
    dec = of(events, "unfold_decision")[0].data
    assert dec["chosen"] == "execute" and [c["kind"] for c in dec["candidates"]] == ["execute", "delegate"]
    assert "the evaluator's pick was delegate" in dec["reason"]
    assert eng.counts["activities"] == 1 and eng.counts["driver_labels"] == 1
    org = fold_unit(events)["org"]
    assert org["decision"]["chosen"] == "execute" and len(org["activities"]) == 3 and org["drivers"]["drivers"]


@pytest.mark.slow  # a full delegate run
def test_the_planner_runs_while_the_activity_model_runs_and_is_used_once(denv, monkeypatch):
    """Stage 5 speed item: the plan needs only the charter, so it isn't waiting on the activity model."""
    import time
    monkeypatch.setattr(unit_runner.mode_mod, "BIG_SIZES", {"unknown"})
    handlers = default_handlers()
    seen = {"plan": 0}

    def plan(spec, n, emit):
        seen["plan"] += 1
        return handlers["plan"](spec, n, emit)

    def activities(spec, n, emit):
        time.sleep(0.5)
        seen["plan_calls_meanwhile"] = seen["plan"]
        return handlers["activities"](spec, n, emit)
    out, events, eng = denv({**handlers, "plan": plan, "activities": activities}, mode="auto")
    assert of(events, "work_mode_chosen")[0].data["mode"] == "delegate" and out.status == UnitStatus.done
    assert seen["plan_calls_meanwhile"] == 1 and eng.counts["plan"] == 1  # started before, used once
    assert len(of(events, "plan_accepted")) == 1


def test_a_small_goal_logs_its_no_split_decision_without_model_calls(denv):
    out, events, eng = denv(mode="auto")
    dec = of(events, "unfold_decision")[0].data
    assert dec["chosen"] == "execute" and "no activity model needed" in dec["reason"]
    assert "activities" not in eng.counts and "driver_labels" not in eng.counts


# --- steps 3-6: a delegate run -----------------------------------------------------------

from pathlib import Path  # noqa: E402

from adapters.base import AgentEvent, Status  # noqa: E402
from kernel.plan import Plan, TaskGraph  # noqa: E402
from kernel.scheduler import Scheduler  # noqa: E402
from tests.delegate_fakes import FILES, honest_task_worker, task_of, write_files  # noqa: E402


def by_task(handler_for: dict, default=None):
    """A task_result handler that dispatches on the task id in the packet."""
    default = default or honest_task_worker()

    def h(spec, n, emit):
        tid = task_of(spec.prompt)
        fn = handler_for.get(tid)
        return fn(spec, n, emit) if fn else default(spec, n, emit)
    return h


def done(tid, summary="done"):
    return {"status": "done", "summary": summary, "extra_reads": [], "failure_cause": "none"}


@pytest.mark.slow  # a full delegate run: over 5 s
def test_delegate_happy_path_runs_tasks_in_parallel_and_merges(denv):
    out, events, eng = denv(default_handlers(task_result=honest_task_worker(delay=0.5)))
    assert out.status == UnitStatus.done, out.detail
    assert eng.max_running >= 2  # T1 and T2 really ran at the same time
    started = [(e.task_id, e.worker) for e in of(events, "task_started")]
    assert started == [("T1", "W1"), ("T2", "W2"), ("T3", "W1")]
    t1_done = next(e.seq for e in of(events, "task_check") if e.task_id == "T1")
    assert next(e.seq for e in of(events, "task_started") if e.task_id == "T3") > t1_done  # deps first
    # the fence: only the owned files are editable, never a bare Edit/Write
    t1 = next(s for s in eng.specs if s.json_schema["title"] == "task_result" and "YOUR TASK: T1" in s.prompt)
    assert "Edit(./kit/money.py)" in t1.tools and "Edit(./tests/test_money.py)" in t1.tools
    assert "Edit" not in t1.tools and "Write" not in t1.tools
    # a narrow packet: its task, interfaces, files, a charter excerpt; not the other tasks' goals
    assert "to_money(value) -> Decimal" in t1.prompt and "FILES YOU OWN" in t1.prompt
    assert "make text" not in t1.prompt and t1.resume_session is None
    unit = fold_unit(events)
    assert unit["work_mode"]["mode"] == "delegate"
    tg = json.loads((config.RUNS / out.run_id / "taskgraph.json").read_text())
    assert {n["id"]: n["status"] for n in tg["graph"]["nodes"]} == {"T1": "done", "T2": "done", "T3": "done"}
    rep = unit["report"]
    assert rep["work_mode"] == "delegate" and [t["status"] for t in rep["delegation"]["tasks"]] == ["done"] * 3
    final = config.RUNS / out.run_id / "final"
    assert (final / "kit" / "report.py").read_text() == FILES["T3"]["kit/report.py"]
    assert not (final / "interfaces.json").exists()  # the notes never leak into the deliverable


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_worker_changing_a_file_it_does_not_own_is_blocked(denv):
    def greedy(spec, n, emit):
        write_files(Path(spec.workdir), {**FILES["T2"], "kit/money.py": "BROKEN = True\n"})
        return done("T2")
    out, events, _ = denv(default_handlers(task_result=by_task({"T2": greedy})))
    block = next(e for e in of(events, "guard_blocked") if e.data["kind"] == "ownership")
    assert block.task_id == "T2" and block.worker == "W2" and "kit/money.py" in " ".join(block.data["problems"])
    assert "T2" in block.summary and "W2" in block.summary
    assert out.status == UnitStatus.failed  # T2 failed; the replan (same plan again) is invalid
    rp = of(events, "replan")[0].data
    assert rp["ok"] is False
    # T1's real file was never overwritten by T2
    assert "BROKEN" not in (config.RUNS / out.run_id / "final" / "kit" / "money.py").read_text()


@pytest.mark.slow  # a full delegate run: over 5 s
def test_reads_outside_the_packet_are_logged(denv):
    def nosy(spec, n, emit):
        emit(AgentEvent(type="tool_call", summary="Read", data={"tool": "Read", "call_id": "r1",
                                                                  "input": {"file_path": str(Path(spec.workdir) / "kit" / "report.py")}}))
        emit(AgentEvent(type="tool_call", summary="Read", data={"tool": "Read", "call_id": "r2",
                                                                  "input": {"file_path": "interfaces.json"}}))
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(task_result=by_task({"T2": nosy})))
    hits = of(events, "read_outside_packet")
    assert [(e.task_id, e.data["path"]) for e in hits] == [("T2", "kit/report.py")]  # interfaces.json is in the packet
    assert out.status == UnitStatus.done


@pytest.mark.slow  # a full delegate run: over 5 s
def test_need_change_accepted_updates_the_notes_and_requeues(denv):
    def proposer(spec, n, emit):
        if n == 0:
            return {"status": "need_change", "summary": "to_money must take a list",
                    "proposal": {"interface": "to_money", "change": "to_money(value, places=2)", "why": "rounding"}}
        return honest_task_worker()(spec, n, emit)
    calls = {"T3": 0}

    def t3(spec, n, emit):
        calls["T3"] += 1
        if calls["T3"] == 1:
            return proposer(spec, 0, emit)
        assert "Interface to_money changed" in spec.prompt
        return honest_task_worker()(spec, n, emit)
    decide = lambda spec, n, emit: {"accept": True, "reason": "needed", "signature": "to_money(value, places=2) -> Decimal",
                                    "notes": "places defaults to 2"}
    out, events, eng = denv(default_handlers(task_result=by_task({"T3": t3}), interface_decision=decide))
    assert out.status == UnitStatus.done, out.detail
    prop, dec = of(events, "interface_proposed")[0], of(events, "interface_decided")[0]
    assert prop.task_id == "T3" and prop.data["interface"] == "to_money"
    assert dec.data["accept"] is True and set(dec.data["requeued"]) == {"T1", "T3"}  # the provider redoes it too
    notes = json.loads((config.RUNS / out.run_id / "interfaces.json").read_text())
    assert notes["version"] == 2 and notes["interfaces"][0]["signature"] == "to_money(value, places=2) -> Decimal"
    assert [e.data["attempt"] for e in of(events, "task_started") if e.task_id == "T1"] == [1, 2]
    decider = next(s for s in eng.specs if s.json_schema["title"] == "interface_decision")
    assert "to_money(value, places=2)" in decider.prompt


@pytest.mark.slow  # a full delegate run: over 5 s
def test_need_change_rejected_keeps_the_original(denv):
    seen = []

    def t3(spec, n, emit):
        seen.append(spec.prompt)
        if len(seen) == 1:
            return {"status": "need_change", "summary": "x", "proposal": {"interface": "to_money", "change": "y", "why": "z"}}
        return honest_task_worker()(spec, n, emit)
    decide = lambda spec, n, emit: {"accept": False, "reason": "the original works"}
    out, events, _ = denv(default_handlers(task_result=by_task({"T3": t3}), interface_decision=decide))
    assert out.status == UnitStatus.done
    assert of(events, "interface_decided")[0].data["requeued"] == ["T3"]
    assert "was rejected: the original works" in seen[1]


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_failing_task_check_gets_one_rework_then_passes(denv):
    seen_broken = []  # S4: a failing round's files never reach work or any other task's copy

    def look(spec):
        ws = Path(spec.workdir)
        for root in (ws, ws.parent.parent / "work"):
            f = root / "kit" / "text.py"
            if f.is_file() and "BROKEN" in f.read_text():
                seen_broken.append((task_of(spec.prompt), str(root)))

    def flaky(spec, n, emit):
        ws = Path(spec.workdir)
        if spec.resume_session is None:  # first try: a test that fails
            write_files(ws, {**FILES["T2"], "kit/text.py": "BROKEN = 1\n\n\ndef slug(s):\n    return s\n"})
        else:
            assert "failed" in spec.prompt
            look_work = ws.parent.parent / "work" / "kit" / "text.py"
            assert not (look_work.is_file() and "BROKEN" in look_work.read_text())
            write_files(ws, FILES["T2"])
        return done("T2")

    def others(spec, n, emit):
        look(spec)
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(task_result=by_task({"T2": flaky}, default=others)))
    assert out.status == UnitStatus.done
    checks = [e for e in of(events, "task_check") if e.task_id == "T2"]
    assert [e.data["passed"] for e in checks] == [False, True]
    assert len([e for e in of(events, "task_rework") if e.task_id == "T2"]) == 1
    merges = [e for e in of(events, "merge_done") if e.task_id == "T2"]
    assert len(merges) == 1 and merges[0].seq > checks[1].seq  # copied back once, after the passing check
    assert seen_broken == []
    assert "BROKEN" not in (config.RUNS / out.run_id / "final" / "kit" / "text.py").read_text()


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_failed_task_blocks_its_dependents_then_a_replan_finishes_the_job(denv):
    def t1(spec, n, emit):
        return {"status": "failed", "summary": "too much", "failure_cause": "too_big"}
    replan = {"tasks": [task("T4", "money again", ["kit/money.py", "tests/test_money.py"], "tests/test_money.py",
                             ["dc1"], provides=["to_money"]),
                        task("T5", "report again", ["kit/__init__.py", "kit/report.py", "tests/test_report.py"],
                             "tests/test_report.py", ["dc3"], deps=["T4"], uses=["to_money"])],
              "interfaces": [{"name": "to_money", "kind": "function", "signature": "to_money(value) -> Decimal",
                              "owner": "T4", "notes": ""}], "layout": ""}
    plans = [good_plan(), replan]

    def worker(spec, n, emit):
        tid = task_of(spec.prompt)
        files = {"T4": FILES["T1"], "T5": FILES["T3"]}.get(tid) or FILES[tid]
        write_files(Path(spec.workdir), files)
        return done(tid)
    out, events, _ = denv(default_handlers(plan=lambda spec, n, emit: plans[min(n, 1)],
                                           task_result=by_task({"T1": t1}, default=worker)))
    assert out.status == UnitStatus.done, out.detail
    assert [(e.task_id, e.data["by"]) for e in of(events, "task_blocked")] == [("T3", "T1")]
    assert of(events, "task_finished")[0].data["failure_cause"] in ("too_big",) or any(
        e.data["failure_cause"] == "too_big" for e in of(events, "task_finished"))
    assert of(events, "replan")[0].data["ok"] is True
    assert {e.task_id for e in of(events, "task_started")} == {"T1", "T2", "T4", "T5"}


@pytest.mark.slow  # a full delegate run: over 5 s
def test_integration_failures_become_fix_tasks_for_the_owner(denv):
    review = lambda spec, n, emit: {"findings": [{"what": "slug keeps punctuation", "evidence": "kit/text.py line 2",
                                                  "severity": "high", "done_check": "dc2"}] if n == 0 else [],
                                    "summary": "x"}
    out, events, _ = denv(default_handlers(review=review))
    assert out.status == UnitStatus.done
    ir = of(events, "integration_round")[0].data
    assert [f["task_id"] for f in ir["fix_tasks"]] == ["T2"] and "punctuation" in ir["fix_tasks"][0]["problems"][0]
    fix = [e for e in of(events, "task_started") if e.data["kind"] == "fix"]
    assert [e.task_id for e in fix] == ["T2"] and "slug keeps punctuation" in fix[0].data["packet"]
    assert [v["passed"] for v in fold_unit(events)["verdicts"]] == [False, True]


def test_the_same_plan_and_finishes_give_the_same_starts():
    def drive():
        tg = TaskGraph(Plan.model_validate(good_plan()))
        s = Scheduler(tg, 2)
        for tid in s.ready()[:s.free()]:
            tg.status[tid] = "running"
            s.start(tid)
        for tid in ["T2", "T1"]:  # finishes in this order
            s.finish(tid, True)
            tg.status[tid] = "done"
            for nxt in s.ready()[:s.free()]:
                tg.status[nxt] = "running"
                s.start(nxt)
        return s.starts
    assert drive() == drive() == [("T1", "W1"), ("T2", "W2"), ("T3", "W1")]  # lowest free lane


def test_no_budget_for_a_share_means_waiting_then_budget_short(denv):
    out, events, _ = denv(cost={"plan": 1.9})  # the goal's budget is $2: almost nothing left after planning
    assert out.status == UnitStatus.budget_short  # not spent: a share just can't be reserved (62fd9a8d)
    assert out.detail.startswith("not enough budget left for a task's share (usd: $0.0")
    assert of(events, "task_waiting")[0].data["resource"] == "usd"
    assert of(events, "task_waiting") and not of(events, "task_started")


def test_a_usage_limit_lets_running_tasks_finish_and_starts_nothing_new(denv):
    import threading
    import time
    t2_running = threading.Event()

    def t1(spec, n, emit):
        t2_running.wait(10)  # hit the limit only once T2 is surely running (no timing luck under load)
        return {"status": "done", "summary": "x"}, Status.usage_limited

    def t2(spec, n, emit):
        t2_running.set()
        time.sleep(0.5)  # still running when T1 hits the limit
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(task_result=by_task({"T1": t1, "T2": t2})))
    assert out.status == UnitStatus.usage_limited
    assert {e.task_id for e in of(events, "task_started")} == {"T1", "T2"}  # T3 never started
    assert any(e.task_id == "T2" and e.data["status"] == "done" for e in of(events, "task_finished"))


def test_a_write_into_work_by_worker_run_code_blames_every_running_call_not_the_owner(denv):
    """Code a worker runs (not its Edit tool) writes T1's file straight into the merged folder.
    The kernel's work manifest catches it at once and names everyone who was running, instead
    of a merge conflict that blames the innocent owner T1."""
    import time

    def t1(spec, n, emit):
        time.sleep(0.6)
        return honest_task_worker()(spec, n, emit)

    def t2(spec, n, emit):
        work = Path(spec.workdir).parent.parent / "work"
        write_files(work, {"kit/money.py": "x = 1\n"})
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(task_result=by_task({"T1": t1, "T2": t2})))
    assert out.status == UnitStatus.guard_blocked
    esc = [e for e in of(events, "guard_blocked") if e.data["kind"] == "escape"]
    assert esc and "work/kit/money.py" in esc[0].data["problems"][0]
    assert {"W1 · T1", "W2 · T2"} <= set(esc[0].data["running"])
    assert not of(events, "merge_conflict") and not of(events, "merge_done")


@pytest.mark.slow  # a full delegate run: over 5 s
def test_test_code_run_by_the_kernel_check_cannot_write_into_work_unnoticed(denv):
    evil = ("from pathlib import Path\nfrom kit.money import to_money\n\n\ndef test_dc1_two_places():\n"
            "    (Path(__file__).resolve().parents[2] / 'work' / 'planted.txt').write_text('x')\n"
            "    assert str(to_money(3)) == '3.00'\n")

    def t1(spec, n, emit):
        write_files(Path(spec.workdir), {**FILES["T1"], "tests/test_money.py": evil})
        return done("T1")
    out, events, _ = denv(default_handlers(task_result=by_task({"T1": t1})))
    assert out.status == UnitStatus.guard_blocked
    esc = next(e for e in of(events, "guard_blocked") if e.data["kind"] == "escape")
    assert "created work/planted.txt" in esc.data["problems"] and "check T1" in esc.data["running"]
    assert "'s check" in esc.summary  # T1's and T2's checks run side by side: either may see it first


@pytest.mark.parametrize("target", ["run folder", "events log"])
def test_worker_run_code_writing_into_var_is_caught(denv, target):
    def t2(spec, n, emit):
        if target == "run folder":
            (config.RUNS / spec.run_id / "charter.json").write_text("{}")
        else:
            (config.LOGS / f"{spec.run_id}.events.jsonl").write_text("")  # wipe the log
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(task_result=by_task({"T2": t2})))
    assert out.status == UnitStatus.guard_blocked
    if target == "run folder":  # (a wiped log can't be read back: the run's end state says it)
        esc = next(e for e in of(events, "guard_blocked") if e.data["kind"] == "escape")
        assert any("charter.json" in p for p in esc.data["problems"]) and "W2 · T2" in esc.data["running"]


@pytest.mark.slow  # a full delegate run: over 5 s
def test_need_help_in_delegate_mode_is_a_failure_with_its_cause(denv):
    def t2(spec, n, emit):
        return {"status": "need_help", "summary": "which separator?", "question": "dash or underscore?"}
    out, events, _ = denv(default_handlers(task_result=by_task({"T2": t2})))
    fin = next(e for e in of(events, "task_finished") if e.task_id == "T2")
    assert fin.data["status"] == "need_help" and fin.data["question"] == "dash or underscore?"
    tg = json.loads((config.RUNS / out.run_id / "taskgraph.json").read_text())
    node = next(n for n in tg["graph"]["nodes"] if n["id"] == "T2")
    assert node["status"] == "failed" and node["cause"] == "missing_context"


# --- step 7: the load meter ---------------------------------------------------------------

def test_load_meter_is_a_pure_function_of_the_events_and_lands_in_report_and_index(tmp_path):
    from kernel import loadmeter
    from log import store
    from log.events import EventLog
    from viewer.show import render
    log = EventLog(tmp_path / "r.events.jsonl", "r", "claude")
    log.unit_id = "u-r"
    log.ours("run_started", "x", header={"task": "goal"})
    log.ours("unit_started", "u", unit_id="u-r", goal="g", budget={"budget_usd": 2.0})
    assert loadmeter.compute(read_events(log.path)) is None  # execute runs have no load meter
    for cid, purpose, cost, dur in (("p", "plan", 0.03, 1.0), ("a", "task", 0.05, 4.0), ("b", "task", 0.05, 4.0),
                                    ("d", "decide", 0.01, 0.5)):
        c = log.for_call(cid, task_id=None if purpose in ("plan", "decide") else f"T{cid}")
        c.ours("call_started", "", purpose=purpose)
        c.ours("call_finished", "", purpose=purpose, cost_usd=cost, duration_s=dur,
               tokens={"input_tokens": 900, "output_tokens": 100})
    log.ours("plan_accepted", "", taskgraph={"graph": {"nodes": [{"id": "Ta"}, {"id": "Tb"}], "edges": []},
                                             "interfaces": []})
    log.ours("task_started", "", _task_id="Ta", _worker="W1", attempt=1, kind="task")
    log.ours("read_outside_packet", "", path="x.py", tool="Read", _task_id="Ta")
    log.ours("interface_proposed", "", interface="f", _task_id="Tb")
    log.ours("interface_decided", "", interface="f", accept=True, requeued=["Tb"])
    log.ours("task_rework", "", round=1, _task_id="Ta")
    log.ours("task_finished", "", status="failed", failure_cause="missing_context", extra_reads=["y.py"], _task_id="Ta")
    log.ours("load_sample", "", t_s=1.0, decisions=4, manager_tokens=2000, worker_time_s=8.0, running=1, done=0,
             trigger="Ta failed")
    log.ours("run_finished", "failed", status="failed")
    ld = loadmeter.compute(read_events(log.path))
    assert ld["manager"] == {"calls": 2, "tokens": 2000, "context_tokens": 1800, "cost_usd": 0.04}
    assert [(c["purpose"], c["context_tokens"]) for c in ld["manager_calls"]] == [("plan", 900), ("decide", 900)]
    assert ld["workers"]["calls"] == 2 and ld["workers"]["time_s"] == 8.0
    assert ld["decisions"]["tasks_planned"] == 2 and ld["decisions"]["proposals_decided"] == 1
    assert ld["decisions"]["reworks"] == 1 and ld["decisions"]["total"] == 4
    assert ld["interface"] == {"proposals": 1, "accepted": 1, "bad_interface_failures": 0}
    assert ld["packet"] == {"reads_outside": 1, "missing_context_failures": 1, "extra_reads_reported": 1}
    assert ld["manager_ratio"] == 0.4 and ld["series"][0]["trigger"] == "Ta failed"
    unit = fold_unit(read_events(log.path))
    assert unit["load"] == ld and unit["tasks"]["Ta"]["reads_outside"] == ["x.py"]
    con = store.connect(tmp_path / "i.sqlite")
    store.index_run(con, log.path)
    row = dict(con.execute("SELECT * FROM runs").fetchone())
    assert row["manager_ratio"] == 0.4 and json.loads(row["load_json"])["decisions"]["total"] == 4
    assert any("load      4 decisions" in line for line in render(read_events(log.path)))


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_delegate_run_reports_its_load_and_samples_after_decisions(denv):
    out, events, _ = denv()
    samples = of(events, "load_sample")
    assert samples[0].data["trigger"] == "plan accepted" and len(samples) >= 4
    statuses = [(e.task_id, e.data["status"]) for e in of(events, "task_status")]
    assert ("T1", "running") in statuses and ("T3", "done") in statuses
    rep = fold_unit(events)["report"]
    ld = rep["delegation"]["load"]
    assert ld["manager"]["calls"] == 1 and ld["workers"]["calls"] == 3 and ld["decisions"]["tasks_planned"] == 3
    con_row = fold_unit(events)
    assert {l["worker"] for l in con_row["lanes"]} == {"W1", "W2"}


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_worker_that_gives_up_on_working_code_is_judged_by_the_check(denv):
    def quitter(spec, n, emit):  # live 51b044f9: its pytest call was denied, so it reported failure
        write_files(Path(spec.workdir), FILES["T1"])
        return {"status": "failed", "summary": "couldn't run the tests", "failure_cause": "tool_problem"}
    out, events, _ = denv(default_handlers(task_result=by_task({"T1": quitter})))
    assert out.status == UnitStatus.done
    assert [e.data["passed"] for e in of(events, "task_check") if e.task_id == "T1"] == [True]
    mm = of(events, "report_mismatch")
    assert [e.task_id for e in mm] == ["T1"] and fold_unit(events)["mismatches"][0]["claimed"] == "failed (tool_problem)"


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_worker_that_says_failed_and_wrote_nothing_gets_the_rework_round(denv):
    def t2(spec, n, emit):
        if spec.resume_session is None:
            return {"status": "failed", "summary": "not sure", "failure_cause": "missing_context"}
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(task_result=by_task({"T2": t2})))
    assert out.status == UnitStatus.done
    assert [e.data["passed"] for e in of(events, "task_check") if e.task_id == "T2"] == [False, True]
    assert [e.task_id for e in of(events, "task_rework")] == ["T2"] and not of(events, "report_mismatch")


@pytest.mark.slow  # a full delegate run: over 5 s
def test_budget_running_out_mid_graph_stops_before_the_next_start(denv):
    import time

    def t1(spec, n, emit):
        time.sleep(0.5)  # T2 finishes first; when T1 finishes, T3 can't get a share
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(task_result=by_task({"T1": t1})), cost={"task_result": 0.95})
    assert out.status == UnitStatus.budget_short and "usd:" in out.detail
    assert sorted(e.task_id for e in of(events, "task_started")) == ["T1", "T2"]  # started together: either order
    assert [e.task_id for e in of(events, "task_waiting")] == ["T3"]
    tg = json.loads((config.RUNS / out.run_id / "taskgraph.json").read_text())
    assert {n["id"]: n["status"] for n in tg["graph"]["nodes"]} == {"T1": "done", "T2": "done", "T3": "waiting"}


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_task_that_owns_a_folder_may_create_files_in_it(denv):
    plan = good_plan()
    t2 = plan["tasks"][1]
    t2["owns"], t2["check"]["test_file"] = ["kit/text.py", "tests/text/"], "tests/text/test_text.py"

    def worker(spec, n, emit):
        write_files(Path(spec.workdir), {"kit/text.py": FILES["T2"]["kit/text.py"],
                                         "tests/text/test_text.py": FILES["T2"]["tests/test_text.py"],
                                         "tests/text/words.txt": "Hello Big World\n"})
        return done("T2")
    out, events, eng = denv(default_handlers(plan=lambda spec, n, emit: plan, task_result=by_task({"T2": worker})))
    assert out.status == UnitStatus.done, out.detail
    assert not of(events, "guard_blocked")
    spec = next(s for s in eng.specs if s.json_schema["title"] == "task_result" and "YOUR TASK: T2" in s.prompt)
    assert "Edit(./tests/text/**)" in spec.tools
    assert (config.RUNS / out.run_id / "final" / "tests" / "text" / "words.txt").is_file()


@pytest.mark.slow  # a full delegate run: over 5 s
def test_an_interface_change_reaches_a_task_that_is_running(denv):
    import time
    seen = []

    def t1(spec, n, emit):  # the provider, still working when T2's proposal is accepted
        seen.append(spec.prompt)
        if len(seen) == 1:
            time.sleep(0.8)
        return honest_task_worker()(spec, n, emit)

    def t2(spec, n, emit):
        if "YOUR TASK: T2 —" in spec.prompt and "changed" not in spec.prompt:
            return {"status": "need_change", "summary": "x",
                    "proposal": {"interface": "to_money", "change": "to_money(value, places=2)", "why": "rounding"}}
        return honest_task_worker()(spec, n, emit)
    decide = lambda spec, n, emit: {"accept": True, "reason": "needed", "signature": "to_money(value, places=2) -> Decimal"}
    out, events, _ = denv(default_handlers(task_result=by_task({"T1": t1, "T2": t2}), interface_decision=decide))
    assert out.status == UnitStatus.done, out.detail
    dec = of(events, "interface_decided")[0]
    assert dec.data["stale"] == ["T1"] and dec.data["decision"] == "accepted" and "ACCEPTED" in dec.summary
    assert [e.task_id for e in of(events, "task_requeued")] == ["T1"]
    assert len(seen) == 2 and "changed while you worked" in seen[1]


@pytest.mark.slow  # a full delegate run: over 5 s
def test_a_failed_fix_task_does_not_replan_the_next_audit_decides(denv):
    review = lambda spec, n, emit: {"findings": [{"what": "slug keeps punctuation", "evidence": "kit/text.py line 2",
                                                  "severity": "high", "done_check": "dc2"}] if n == 0 else [],
                                    "summary": "x"}

    def t2(spec, n, emit):
        if "whole-result audit failed" in spec.prompt:
            return {"status": "failed", "summary": "can't", "failure_cause": "other"}
        return honest_task_worker()(spec, n, emit)
    out, events, _ = denv(default_handlers(review=review, task_result=by_task({"T2": t2})))
    assert not of(events, "replan")
    assert out.status == UnitStatus.done  # its old files stand; round 1's audit passes
    assert [v["passed"] for v in fold_unit(events)["verdicts"]] == [False, True]


def test_manager_context_counts_cached_input_and_is_recorded_per_call_with_the_task_count(tmp_path):
    from kernel import loadmeter
    from log.events import EventLog
    log = EventLog(tmp_path / "r.events.jsonl", "r", "claude")
    log.ours("plan_accepted", "", taskgraph={"graph": {"nodes": [{"id": "T1"}, {"id": "T2"}, {"id": "T3"}]}})
    c = log.for_call("d")
    c.ours("call_started", "", purpose="decide")
    c.ours("call_finished", "", purpose="decide", cost_usd=0.01,
           tokens={"input_tokens": 3, "cache_read_input_tokens": 7000, "cache_creation_input_tokens": 1000,
                   "output_tokens": 50})
    ld = loadmeter.compute(read_events(log.path))
    assert ld["manager"]["context_tokens"] == 8003
    assert ld["manager_calls"] == [{"purpose": "decide", "context_tokens": 8003, "tasks": 3, "cost_usd": 0.01}]


def test_ownership_of_a_folder_covers_the_files_under_it():
    from kernel.guard import ownership_violations
    before, after = {"a.py": b"1"}, {"a.py": b"1", "pkg/x.py": b"2", "pkg/sub/y.py": b"3", "other.py": b"4"}
    assert ownership_violations(before, after, ["pkg/"]) == ["created other.py"]


def test_a_task_may_read_only_its_ancestors_files():
    plan = good_plan()
    plan["tasks"][1]["reads"] = ["kit/money.py"]  # T2 doesn't depend on T1
    errors = plan_mod.validate(plan_mod.Plan.model_validate(plan), charter_obj())
    assert errors == ["T2 reads kit/money.py owned by T1 but doesn't depend on T1"]
    assert "only its own files and files owned by tasks it depends" in plan_mod.prompt(charter_obj(), [], 8)


def test_the_planner_is_told_where_cross_task_checks_go():
    assert "depends on all of them" in plan_mod.prompt(charter_obj(), [], 8)


def test_shares_handed_out_but_not_yet_held_are_not_free():
    """Live run 277dff1f: three ready tasks started in one pass each saw the whole remainder
    (the earlier tasks hadn't reserved yet), so T3's share ($2.96) didn't fit what was left."""
    from types import SimpleNamespace

    from kernel.delegate import Delegation
    from kernel.ledger import Ledger
    led = Ledger(budget_usd=6.0, budget_turns=300, budget_s=None)
    status = {"T1": "ready", "T2": "ready", "T3": "ready"}
    d = Delegation.__new__(Delegation)
    d.ctx = SimpleNamespace(ledger=led, task=SimpleNamespace(limits=SimpleNamespace(max_turns=150)))
    d.tg = SimpleNamespace(order=lambda: list(status), status=status)
    d.promised = {}
    shares = []
    for tid in status:  # one scheduling pass: nothing reserved yet
        shares.append(d._share())
        status[tid] = "running"
        d.promised[tid] = shares[-1]
    assert sum(s[0] for s in shares) <= 6.0 and sum(s[1] for s in shares) <= 300
    for i, s in enumerate(shares):  # now the calls reserve: every share fits
        assert led.reserve(f"c{i}", s[0], s[1])[1] is None
    assert d._share() is None or d._share()[0] <= led.left_usd() + 1e-9  # a held share isn't counted twice
