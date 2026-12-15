"""One mode, design point 3 offline (docs/one_mode_plan.md, kernel/midwork.py): a worker or a task worker
that finds its job bigger than planned ends its call with status "need_divide"; the kernel logs it as the
unit's choice (when "mid_work"), checks the same hard limits as at the start, and applies it through the
Stage 5 safe change protocol (a task: op promote; a work_myself unit: op split). A refusal resumes the same
worker session, which finishes the job itself. Fake engine only.

How to script a mid-work divide with the fake engine (tests/delegate_fakes.py):
  * a task: the `task_result` handler, on the task's first call, writes some of its files and returns
    {"status": "need_divide", "summary": ..., "divide": {"reason": ..., "parts": [{"title", "owns",
    "done_checks"}]}}. The promoted child unit (<unit>.<task id lower>) runs its own `choose` and
    `worker_result` calls in .../children/<task id lower>-<attempt>-<id>/... (see `sandbox_unit`).
  * a work_myself unit: the `worker_result` handler returns the same shape on the unit's first call; the
    children of the split run their own calls in .../children/c1-..., c2-...
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kernel import protocol
from kernel.tree import tree_of
from kernel.unit import UnitStatus
from kernel.unit_runner import after_charter
from log.events import read_events
from tests.delegate_fakes import FILES, GOAL, FakeEngine, chooser, default_handlers, task_of, write_files
from tests.stage3_fakes import DUO_FILES, duo_charter, duo_handlers, kit_charter, root  # noqa: F401

PARTIAL = {"kit/money.py": "from decimal import Decimal\n\n\ndef to_money(value):\n    raise NotImplementedError\n"}
T1_DIVIDE = {"status": "need_divide", "summary": "money is bigger than planned",
             "divide": {"reason": "money needs rounding rules and currency parsing: more than one worker's budget",
                        "parts": [{"title": "money", "owns": ["kit/money.py", "tests/test_money.py"],
                                   "done_checks": ["dc1"]}]}}


def sandbox_unit(work: Path) -> str | None:
    """The child id a call runs for: its sandbox is .../children/<cid>-<attempt>-<id>/..."""
    parts = work.parts
    found = [parts[i + 1] for i in range(len(parts) - 1) if parts[i] == "children"]
    return found[-1].rsplit("-", 2)[0] if found else None


def kinds(ctx, *types):
    return [e for e in read_events(ctx.log.path) if e.type in types]


def total(ledger):
    return ledger.spent_usd + ledger.held_usd() + ledger.left_usd()


def dividing_task(tid="T1", answer=T1_DIVIDE, seen=None):
    """A task worker that asks to divide `tid` on its first call and is honest otherwise (and when resumed)."""
    seen = seen if seen is not None else {}

    def handler(spec, n, emit):
        t = task_of(spec.prompt) or ("resumed" if spec.resume_session else None)
        if t == tid and not seen.get(tid):
            seen[tid] = spec.call_id
            write_files(Path(spec.workdir), PARTIAL)
            return answer
        if spec.resume_session and t not in FILES:  # the resumed session after a refusal (no YOUR TASK line)
            t = seen.get("resumed_as", tid)
        write_files(Path(spec.workdir), FILES[t])
        return {"status": "done", "summary": f"{t} done", "extra_reads": [], "failure_cause": None}
    return handler


def child_worker(files_of):
    """The worker of a child unit: writes files_of[cid] in its own sandbox."""
    def handler(spec, n, emit):
        cid = sandbox_unit(Path(spec.workdir))
        write_files(Path(spec.workdir), files_of.get(cid, {}))
        return {"status": "done", "summary": f"{cid} done", "claims": ["did it"]}
    return handler


def run_delegate(ctx, charter=None):
    charter = charter or kit_charter()
    ctx.options.update(mode="delegate", goal=charter.goal)
    return after_charter(ctx, charter)


@pytest.fixture
def steady(monkeypatch):
    """The observation window's health score stays flat: no rollback at the final observation."""
    monkeypatch.setattr(protocol, "measure", lambda *_a, **_k: 0.0)


# --- a task divides mid-work: it becomes a child unit through the protocol (op promote) ------------------

def test_a_task_divides_mid_work_and_becomes_a_child_unit(root, steady):
    budget = 8.0
    ctx, eng = root(default_handlers(task_result=dividing_task(), worker_result=child_worker({"t1": FILES["T1"]})),
                    budget=budget)
    status, detail, *_ = run_delegate(ctx)
    assert status == UnitStatus.done, detail
    uid = f"{ctx.unit_id}.t1"
    ev = read_events(ctx.log.path)

    # the order: the task's choice, its check, the protocol change, the child run, the merge. A change the
    # protocol refuses only because a unit is busy that moment (a checkpoint) is tried again at once: the
    # chain follows the plan that was applied.
    applied = [e.data for e in ev if e.type == "restructure_applied"]
    assert [a["op"] for a in applied] == ["promote"]
    plan_id, plan = applied[0]["plan_id"], applied[0]["plan"]
    last_try = max(i for i, e in enumerate(ev) if e.type == "restructure_proposed" and e.data["plan_id"] == plan_id)
    chain = [e for i, e in enumerate(ev)
             if (e.type in ("unit_choice", "unit_choice_checked") and e.data.get("when") == "mid_work")
             or (e.type.startswith("restructure_") and e.data.get("plan_id") == plan_id and i >= last_try)
             or (e.type in ("task_promoted", "child_report", "merge_done") and e.task_id == "T1")]
    order = [t for i, t in enumerate(e.type for e in chain) if i == 0 or chain[i - 1].type != t]
    assert order == ["unit_choice", "unit_choice_checked", "restructure_proposed", "restructure_checked",
                     "restructure_applied", "task_promoted", "child_report", "merge_done"]
    choice, checked = chain[0].data, chain[1].data
    assert (choice["tool"], choice["when"], choice["by"]) == ("divide", "mid_work", f"{ctx.unit_id}/T1")
    assert choice["midwork"]["source"] == "task" and choice["midwork"]["task"] == "T1"
    assert choice["evidence"]["inputs"]["partial_files"] == ["kit/money.py"]
    assert checked["accepted"] and checked["next"] == "proceed" and checked["by"] == f"{ctx.unit_id}/T1"
    assert all(r["passed"] for r in checked["rules"] if r["hard"])
    assert {e.data["op"] for e in ev if e.type.startswith("restructure_")} == {"promote"}
    assert plan["op"] == "promote" and plan["unit"] == ctx.unit_id
    assert plan["add"][0]["unit_id"] == uid and plan["add"][0]["task"] == "T1"
    assert plan["add"][0]["owns"] == ["kit/money.py", "tests/test_money.py"] and plan["add"][0]["done_checks"] == ["dc1"]
    assert plan["add"][0]["seed_files"] == ["kit/money.py"]
    assert chain[-2].data["status"] == "done" and chain[-1].data["unit_id"] == uid
    assert any(e.type == "orggraph_version" and e.data.get("op") == "promote" for e in ev)

    # the org graph shows the new unit under the delegating unit
    og = tree_of(ctx).og
    assert og.units[uid]["parent"] == ctx.unit_id and og.units[uid].get("promoted_from") == "T1"
    assert og.units[uid]["status"] == "done"
    # the child seeded from the task's partial file, chose its own tool and finished its part
    assert of_unit(ev, "unit_choice", uid)[0]["tool"] == "work_myself"
    assert (ctx.sandbox.work / "kit/money.py").read_text(encoding="utf-8") == FILES["T1"]["kit/money.py"]
    assert tree_of(ctx).og is not None and protocol.promoted_specs(ctx) == {}
    # money is conserved: what the parent spent (its children's spend is booked to it) plus what is left
    assert not ctx.ledger.reserved, ctx.ledger.reserved
    assert total(ctx.ledger) == pytest.approx(budget)
    assert ctx.ledger.spent_usd <= budget


def of_unit(events, type_, unit_id):
    return [e.data for e in events if e.type == type_ and e.unit_id == unit_id]


# --- a work_myself unit divides mid-work into two children via split ------------------------------------

def test_a_work_myself_unit_divides_mid_work_into_two_children(root, steady):
    budget = 4.0
    first = {}

    def worker(spec, n, emit):
        work = Path(spec.workdir)
        cid = sandbox_unit(work)
        if cid is None and not first:
            first["call"] = spec.call_id
            write_files(work, {"calc/__init__.py": "", "calc/ops.py": "def add(a, b):\n    return a + b\n"})
            return {"status": "need_divide", "summary": "two packages, more than one worker",
                    "divide": {"reason": "calc and words are separate packages, each with its own tests",
                               "parts": [{"title": "calculator", "owns": ["calc/", "tests/test_ops.py"]},
                                         {"title": "slugs", "owns": ["words/", "tests/test_text.py"]}]}}
        part = {"c1": "calc", "c2": "words"}.get(cid)
        write_files(work, DUO_FILES[part] if part else {})
        return {"status": "done", "summary": f"{cid} done", "claims": ["did it"]}

    ctx, eng = root(duo_handlers(choose=chooser("work_myself"), worker_result=worker), budget=budget)
    charter = duo_charter()
    ctx.options.update(goal=charter.goal)
    status, detail, *_ = after_charter(ctx, charter)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    mid = [e.data for e in ev if e.type in ("unit_choice", "unit_choice_checked") and e.data.get("when") == "mid_work"]
    assert [m["tool"] for m in mid] == ["divide", "divide"]
    assert mid[0]["by"] == ctx.unit_id and mid[0]["midwork"] == {"source": "worker", "call_id": first["call"],
                                                                 "round": 0}
    assert mid[1]["accepted"] and mid[1]["next"] == "proceed" and len(mid[1]["parts"]) == 2
    applied = [e.data for e in ev if e.type == "restructure_applied"]
    assert [a["op"] for a in applied] == ["split"] and applied[0]["unit_id"] == ctx.unit_id
    kids = sorted(u for u, d in tree_of(ctx).og.units.items() if d["parent"] == ctx.unit_id)
    assert kids == [f"{ctx.unit_id}.c1", f"{ctx.unit_id}.c2"]
    for kid in kids:  # each child is a full unit: it chose its own tool and reported
        assert of_unit(ev, "unit_choice", kid)
    # the worker's partial files stayed; the children finished both parts in the parent's work folder
    assert (ctx.sandbox.work / "calc/ops.py").is_file() and (ctx.sandbox.work / "words/text.py").is_file()
    assert eng.counts["worker_result"] == 3  # the parent's one call, then one per child
    assert not ctx.ledger.reserved and total(ctx.ledger) == pytest.approx(budget)


# --- refusals mid-work: the same worker session goes on and finishes the job itself --------------------

def test_a_work_myself_divide_past_max_depth_is_refused_and_the_worker_finishes(root):
    calls = []

    def worker(spec, n, emit):
        calls.append(spec.resume_session)
        if n == 0:
            return {"status": "need_divide", "summary": "too big", "divide": {"reason": "two packages"}}
        for files in DUO_FILES.values():
            write_files(Path(spec.workdir), files)
        return {"status": "done", "summary": "did both", "claims": ["did it"]}

    ctx, eng = root(duo_handlers(choose=chooser("work_myself"), worker_result=worker), budget=3.0, depth=2)
    ctx.may_unfold = False  # a unit at the depth limit (max depth 3): what kernel/child.py sets for it
    charter = duo_charter()
    ctx.options.update(goal=charter.goal)
    status, detail, *_ = after_charter(ctx, charter)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    checked = [e.data for e in ev if e.type == "unit_choice_checked" and e.data.get("when") == "mid_work"]
    assert len(checked) == 1 and not checked[0]["accepted"] and checked[0]["next"] == "fallback"
    assert checked[0]["refused"].startswith("depth: may divide"), checked[0]["rules"]
    assert not [e for e in ev if e.type.startswith("restructure_")]
    # the second call resumed the first session and was told why
    assert calls[1] is not None
    resumed = [s for s in eng.specs if s.json_schema["title"] == "worker_result"][1]
    assert "REFUSED" in resumed.prompt and checked[0]["refused"] in resumed.prompt
    assert tree_of(ctx).og is None or len(tree_of(ctx).og.units) == 1


def test_a_task_divide_without_money_for_a_child_is_refused_and_the_task_worker_finishes(root, steady):
    budget = 2.0  # a task's share is below the minimum child budget
    seen = {"resumed_as": "T1"}
    ctx, eng = root(default_handlers(task_result=dividing_task(seen=seen)), budget=budget)
    status, detail, *_ = run_delegate(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    checked = [e.data for e in ev if e.type == "unit_choice_checked" and e.data.get("when") == "mid_work"]
    assert len(checked) == 1 and not checked[0]["accepted"] and checked[0]["by"] == f"{ctx.unit_id}/T1"
    assert "min budget per child" in checked[0]["refused"]
    assert not [e for e in ev if e.type.startswith("restructure_")]
    t1 = [s for s in eng.specs if s.json_schema["title"] == "task_result" and
          (task_of(s.prompt) == "T1" or s.resume_session == seen["T1"])]
    assert len(t1) == 2 and t1[1].resume_session == seen["T1"] and "REFUSED" in t1[1].prompt
    assert (ctx.sandbox.work / "kit/money.py").read_text(encoding="utf-8") == FILES["T1"]["kit/money.py"]
    assert "t1" not in {u.rsplit(".", 1)[-1] for u in (tree_of(ctx).og.units if tree_of(ctx).og else {})}
    assert not ctx.ledger.reserved and total(ctx.ledger) == pytest.approx(budget)


# --- checkpoint/resume: the promoted child pauses for a human, the run resumes it ------------------------

@pytest.fixture
def env(tmp_path, monkeypatch):
    """go(handlers, budget) -> (outcome, engine): a whole delegate run of the kit goal with a larger budget."""
    from kernel import config, unit_runner
    from kernel import tasks as tasks_mod
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    watched = tmp_path / "watched"
    watched.mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [watched])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    monkeypatch.setattr(unit_runner.versions, "project_commit", lambda: {"commit": None, "dirty": True})

    def go(handlers, budget):
        import yaml

        def goal_task(goal, folder):
            task = tasks_mod.goal_task(goal, folder)
            data = yaml.safe_load((folder / "task.yaml").read_text(encoding="utf-8"))
            data["limits"]["max_budget_usd"] = budget
            (folder / "task.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
            return tasks_mod.load_task_dir(folder) if task else task
        monkeypatch.setattr(unit_runner, "goal_task", goal_task)
        eng = FakeEngine(config.LOGS, handlers)
        monkeypatch.setattr(unit_runner, "make_engine", lambda name: eng)
        return unit_runner.run_unit(goal=GOAL, mode="delegate", check=False), eng
    return go


def test_a_promoted_child_that_asks_for_help_pauses_the_run_and_resumes(env, steady):
    from kernel import config, unit_runner
    from tests.delegate_fakes import rule_chooser
    budget = 8.0
    asked = []

    def choose(spec, n, emit):
        if sandbox_unit(Path(spec.workdir)) == "t1" and not asked:
            asked.append(spec.call_id)
            return {"tool": "ask_for_help", "reason": "the rounding rule is unclear",
                    "question": "Round half up or half even?"}
        return rule_chooser(spec, n, emit)

    paused, eng = env(default_handlers(task_result=dividing_task(), choose=choose,
                                       worker_result=child_worker({"t1": FILES["T1"]})), budget)
    assert paused.status == UnitStatus.needs_human, paused.detail
    run_dir = config.RUNS / paused.run_id
    saved = json.loads((run_dir / "unit.json").read_text(encoding="utf-8"))
    root_id = saved["unit_id"]
    uid = f"{root_id}.t1"
    promoted = saved["checkpoint"]["restructure"]["promoted"]
    assert list(promoted) == [root_id] and list(promoted[root_id]) == ["T1"]
    assert promoted[root_id]["T1"]["cid"] == "t1"
    ev = read_events(config.LOGS / f"{paused.run_id}.events.jsonl")
    assert [e.data["op"] for e in ev if e.type == "restructure_applied"] == ["promote"]
    nh = [e for e in ev if e.type == "needs_human"]
    assert nh and "Round half up" in json.dumps(nh[-1].data)

    resumed = unit_runner.answer_unit(paused.run_id, "Half up.")
    assert resumed.status == UnitStatus.done, resumed.detail
    ev = read_events(config.LOGS / f"{paused.run_id}.events.jsonl")
    reports = [e.data for e in ev if e.type == "child_report" and e.data.get("unit_id") == uid]
    assert [r["status"] for r in reports] == ["needs_human", "done"]
    merged = [e.data for e in ev if e.type == "merge_done" and e.task_id == "T1"]
    assert merged and merged[-1]["unit_id"] == uid
    assert [e.data["op"] for e in ev if e.type == "restructure_applied"] == ["promote"]  # not applied twice
    # the child's second choice saw the answer; the task's own worker never ran again
    t1_calls = [s for s in eng.specs if s.json_schema["title"] == "task_result" and task_of(s.prompt) == "T1"]
    assert len(t1_calls) == 1
    graph = json.loads((run_dir / "orggraph.json").read_text(encoding="utf-8"))
    assert {u["unit_id"]: u["parent"] for u in graph["units"]}[uid] == root_id
    assert (run_dir / "final" / "kit/money.py").read_text(encoding="utf-8") == FILES["T1"]["kit/money.py"]
