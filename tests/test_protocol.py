"""Fake-run coverage for structural transfers and health-triggered rollback."""

import json
from dataclasses import replace

import time
from types import SimpleNamespace

import pytest

from kernel import alarms, checkpoint, config, diagnosis, loadmeter, oscillation, protocol, restructure as rs, s5, unit_runner
from kernel.child import ChildResult, ChildSpec, carve, push_registry
from kernel.contracts import Registry
from kernel.delegate import Delegation
from kernel.functions import table_of
from kernel.ledger import Ledger
from kernel.mode import Decision
from kernel.org import Unfolding, run_graph
from kernel.orggraph import OrgGraph
from kernel.plan import Plan, TaskGraph, TaskSpec
from kernel.tree import CancelScope, tree_of
from kernel.unit import UnitStatus
from kernel.unit_runner import _audit, after_charter
from log.events import read_events
from sandbox.manager import LocalSandbox
from tests.delegate_fakes import FILES, GOAL, FakeEngine, honest_task_worker, write_files
from tests.stage3_fakes import (DUO_FILES, DUO_GOAL, DUO_SRC, default_handlers, duo_charter, duo_handlers,
                                kit_charter, root)  # noqa: F401


@pytest.fixture
def running(root, monkeypatch):
    ctx, engine = root(duo_handlers(), budget=8)
    ctx.options["goal"] = DUO_GOAL
    charter = duo_charter()
    ctx.owns = [*DUO_FILES["calc"], *DUO_FILES["words"]]
    ctx.run_dir.joinpath("charter.json").write_text(charter.model_dump_json(), encoding="utf-8")
    ctx.org = org = Unfolding(ctx, charter, Decision("unfold", "test", [], {}, "unfold"), _audit)
    tree = tree_of(ctx)
    tree.og.update(ctx.unit_id, owns=list(ctx.owns), budget={"carved_usd": 8})
    table = table_of(ctx)
    boxes = []
    children = {}
    for i, part in enumerate(("calc", "words"), 1):
        cid = f"c{i}"
        uid = org.uid(cid)
        owns = list(DUO_FILES[part])
        dc = charter.done_checks[i - 1]
        child_charter = charter.model_copy(update={"done_checks": [dc]}, deep=True)
        sp = org.specs[cid] = ChildSpec(cid, child_charter, owns, 2.0, 15, sources=[DUO_SRC[part]])
        held, refused = carve(ctx, sp)
        assert refused is None
        assert tree.admit(ctx.unit_id, uid, 1) is None
        org.og.add(uid, parent=ctx.unit_id, depth=1, title=part, owns=owns, done_checks=[dc.id],
                   activities=[f"A{i}"], budget={"carved_usd": held["usd"]})
        run_dir = ctx.run_dir / "children" / cid
        run_dir.mkdir(parents=True)
        box = LocalSandbox(f"{ctx.run_id}/children/{cid}")
        boxes.append(box)
        box.create()
        box.setup(ctx.sandbox.work)
        write_files(box.work, DUO_FILES[part])
        child = replace(ctx, unit_id=uid, parent_unit_id=ctx.unit_id, depth=1, sandbox=box, run_dir=run_dir,
                        ledger=Ledger(held["usd"], held["turns"], None), owns=list(owns), org=None,
                        log=ctx.log.for_unit(uid, ctx.unit_id), cancel=CancelScope(ctx.cancel), notes=[])
        table.add_unit(uid, ctx.unit_id, child_charter, 1)
        tree.started(child)
        org.live[cid] = children[part] = child
    interface = {"name": "slug", "kind": "function", "signature": "slug(s: str) -> str", "owner": "c2",
                 "users": ["c1"]}
    org.registry = Registry([interface], ctx.run_dir / "interfaces" / "registry.json")
    for child in children.values():
        push_registry(child, org.registry.data(), "Initial registry")
    org.og.link(org.uid("c2"), org.uid("c1"), "interface:slug")
    scores = [0.0]
    monkeypatch.setattr(protocol, "measure", lambda ctx, unit: scores[0])
    yield ctx, children, scores
    for box in boxes:
        box.delete()


def total(ledger):
    return ledger.spent_usd + ledger.held_usd() + ledger.left_usd()


def rollback(ctx, scores):
    scores[0] = 1
    assert protocol.observe(ctx, force=True)
    assert total(ctx.ledger) == pytest.approx(8)
    assert ctx.org.og.history[-1]["op"] == "rollback"
    events = [e.type for e in read_events(ctx.log.path) if e.type.startswith("restructure_")]
    assert events[-1] == "restructure_rolled_back"


@pytest.mark.parametrize("parent", [False, True])
def test_merge_transfers_the_live_carve_files_and_registry_then_rolls_back(running, parent):
    ctx, children, scores = running
    calc, words = children["calc"], children["words"]
    target = ctx if parent else calc
    words.ledger.add("work", "work", 0.2, {}, 1)
    before = total(ctx.ledger)
    incoming = rs.merge(ctx.org.og.to_json(), words.unit_id, target.unit_id, "idle")
    assert protocol.submit(ctx, incoming, decided_by=ctx.unit_id)
    assert words.unit_id not in ctx.org.og.units and not ctx.org.registry.items
    assert words.ledger.left_usd() == pytest.approx(0)
    assert target.ledger.left_usd() == pytest.approx((4 if parent else 2) + 1.8)
    assert (target.sandbox.work / "words/text.py").read_text() == DUO_FILES["words"]["words/text.py"]
    assert total(ctx.ledger) == pytest.approx(before)
    write_files(target.sandbox.work, {"words/text.py": "# unchecked edit\n"})
    rollback(ctx, scores)
    assert words.unit_id in ctx.org.og.units and ctx.org.registry.items
    assert words.ledger.left_usd() == pytest.approx(1.8)
    assert (words.sandbox.work / "words/text.py").read_text() == DUO_FILES["words"]["words/text.py"]
    assert not (target.sandbox.work / "words/text.py").exists()
    assert read_events(ctx.log.path)[-1].data["discarded"] == ["words/text.py"]


def test_task_and_file_go_to_the_destination_queue_and_return_on_rollback(running):
    ctx, children, scores = running
    calc, words = children["calc"], children["words"]
    source_charter = ctx.org.specs["c2"].charter
    task = TaskSpec(id="T1", title="slug", goal="Build slug", owns=["words/text.py", "tests/test_text.py"],
                    check={"test_file": "tests/test_text.py", "what": "slug lowercases words"}, done_checks=["dc2"])
    words.delegation = Delegation(words, source_charter, TaskGraph(Plan(tasks=[task])), _audit)
    calc.delegation = Delegation(calc, ctx.org.specs["c1"].charter, TaskGraph(Plan(tasks=[])), _audit)
    graph = ctx.org.og
    before = {p for uid in graph.children(ctx.unit_id) for p in graph.units[uid]["owns"]}
    plan = rs.reassign(ctx.org.og.to_json(), task.id, "task", words.unit_id, calc.unit_id, task.owns, "balance")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    assert {p for uid in graph.children(ctx.unit_id) for p in graph.units[uid]["owns"]} == before
    assert set(graph.units[ctx.unit_id]["owns"]) == before
    assert not words.delegation.tg.tasks
    assert calc.delegation.sched.ready() == ["T1"]
    assert (calc.sandbox.work / "words/text.py").is_file()
    assert total(ctx.ledger) == pytest.approx(8)
    rollback(ctx, scores)
    assert words.delegation.sched.ready() == ["T1"]
    assert not calc.delegation.tg.tasks
    assert (words.sandbox.work / "words/text.py").is_file()


def test_recharter_is_grounded_and_restores_the_live_contract(running):
    ctx, children, scores = running
    calc = children["calc"]
    charter = ctx.org.specs["c1"].charter
    initial = charter.transformation
    plan = rs.recharter(ctx.org.og.to_json(), calc.unit_id,
                        {"goal": charter.goal, "transformation": "Keep the calculation contract"}, "new context")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    paused = [e.data["unit_id"] for e in read_events(ctx.log.path) if e.type == "unit_paused"]
    assert paused == [calc.unit_id]
    assert charter.transformation == "Keep the calculation contract"
    assert total(ctx.ledger) == pytest.approx(8)
    rollback(ctx, scores)
    assert charter.transformation == initial
    assert set(checkpoint.manifest(calc)) == set(DUO_FILES["calc"]) | {"interfaces/registry.json"}


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_answer_decides_the_original_goal_changing_plan(running, answer):
    ctx, children, _ = running
    calc = children["calc"]
    charter = ctx.org.specs["c1"].charter
    original_goal = charter.goal
    goal = f"Focus on the calculation. {DUO_SRC['calc']}."
    plan = rs.recharter(ctx.org.og.to_json(), calc.unit_id, {"goal": goal})
    assert not protocol.submit(ctx, plan)
    [question] = alarms.pending(ctx)
    assert question["plan_id"] == plan.id and question["plan"] == plan.as_dict()
    ctx.tree.extra["alarms"]["questions"].clear()
    alarms.answered(ctx, [question], answer)

    events = [event for event in read_events(ctx.log.path) if event.data.get("plan_id") == plan.id]
    if answer == "yes":
        assert charter.goal == goal and ctx.tree.goal == DUO_GOAL
        assert events[-1].type == "restructure_applied" and events[-1].data["approved_by"] == "human"
    else:
        assert charter.goal == original_goal and ctx.org.og.history[-1]["op"] == "create"
        assert events[-1].type == "restructure_checked" and events[-1].data["rule"] == "human_refused"
        assert events[-1].data["passed"] is False


def test_human_approval_still_checks_original_goal_sources(running):
    ctx, children, _ = running
    calc = children["calc"]
    charter = ctx.org.specs["c1"].charter
    change = {"goal": "Build an unrelated app", "constraints": [
        {"text": "Use a touchscreen", "source_trace": "an unrelated app on a touchscreen"}]}
    plan = rs.recharter(ctx.org.og.to_json(), calc.unit_id, change)
    assert not protocol.submit(ctx, plan)
    alarms.answered(ctx, alarms.pending(ctx), "yes")
    assert charter.goal != change["goal"]
    last = read_events(ctx.log.path)[-1]
    assert last.type == "restructure_checked" and last.data["rule"] == "original_goal"


def test_s4_resplit_is_refused_after_a_recent_merge(running):
    ctx, children, _ = running
    calc, words = children["calc"], children["words"]
    merge = rs.merge(ctx.org.og.to_json(), words.unit_id, calc.unit_id, "combine the work")
    assert protocol.submit(ctx, merge)
    proposal = s5.Proposal(action="resplit", why="split the work back up", details={})
    applied, _ = ctx.org.apply_s4("c1", proposal)
    assert not applied
    last = read_events(ctx.log.path)[-1]
    assert last.type == "restructure_checked" and last.data["rule"] == "split_merge_cooldown"
    assert ctx.org.og.history[-1]["op"] == "merge"


def test_narrowing_quality_bar_checks_each_done_report(running):
    from kernel.guard import EscapeWatch

    ctx, children, _ = running
    org, calc = ctx.org, children["calc"]
    table = table_of(ctx)
    assert table.right(calc.unit_id, "quality_bar") == "propose"
    assert protocol.submit(ctx, rs.adjust_rights(table.rows, calc.unit_id, "quality_bar", "never"))
    org.watch = EscapeWatch(ctx.sandbox.work, ctx.run_dir, ctx.log.path.parent, ctx.run_id,
                            {"orggraph.json": org.og.matches_file}, skip=("children/",))
    claims = {"checks": [{"name": "done_checks", "passed": True}]}
    files = {path: body.encode() for path, body in DUO_FILES["calc"].items()}
    report = ChildResult("c1", calc.unit_id, UnitStatus.done, None, claims, changes=files)
    assert org._handle(report) is None and report.status == UnitStatus.done

    # A second done report from the same unit must face a fresh check, and failing work stays out.
    hollow = {**files, "tests/test_ops.py": b"def test_dc1_add():\n    assert True\n"}
    retry = ChildResult("c1", calc.unit_id, UnitStatus.done, None, claims, changes=hollow, start=files)
    org._handle(retry)
    assert retry.status == UnitStatus.failed
    assert (ctx.sandbox.work / "tests/test_ops.py").read_bytes() == files["tests/test_ops.py"]
    checks = [e.data for e in read_events(ctx.log.path) if e.type == "spot_check"]
    assert [(c["unit_id"], c["passed"]) for c in checks] == [(calc.unit_id, True), (calc.unit_id, False)]


def test_narrowed_quality_bar_requires_a_passing_audit_rerun(running, monkeypatch):
    from sandbox import manager

    ctx, children, _ = running
    calc = children["calc"]
    table = table_of(ctx)
    assert protocol.submit(ctx, rs.adjust_rights(table.rows, calc.unit_id, "quality_bar", "never"))

    def empty_rerun(copy, paths, scratch, *, name):
        assert name == "quality"
        return {"cases": []}

    monkeypatch.setattr(manager, "safe_pytest", empty_rerun)
    passed, checks, _ = _audit(calc, ctx.org.specs["c1"].charter, 0)
    assert not passed
    by_name = {c["name"]: c for c in checks}
    assert by_name["done_checks"]["passed"]
    assert by_name["quality_bar"]["missing"] == ["dc1"]


def test_rights_change_is_read_by_the_kernel_and_worsening_is_undone(running):
    ctx, children, scores = running
    calc = children["calc"]
    table = table_of(ctx)
    plan = rs.adjust_rights(table.rows, calc.unit_id, "interface_changes", "never", "audit mismatches")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    assert table.right(calc.unit_id, "interface_changes") == "never"
    assert total(ctx.ledger) == pytest.approx(8)
    rollback(ctx, scores)
    assert table.right(calc.unit_id, "interface_changes") == "propose"


@pytest.mark.parametrize("window_elapsed", [True, False])
def test_delegate_root_measures_and_clears_the_change(root, monkeypatch, window_elapsed):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(protocol, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock.now))
    worker = honest_task_worker()

    def work(spec, n, emit):
        if window_elapsed:
            clock.now = protocol._window() + 1
        return worker(spec, n, emit)

    def review(spec, n, emit):
        assert ("observation" not in state) == window_elapsed
        return {"findings": [], "summary": "fine"}

    ctx, _ = root(default_handlers(task_result=work, review=review))
    ctx.options["mode"] = "delegate"
    tree = tree_of(ctx)
    tree.og = OrgGraph(ctx.unit_id)
    state = protocol._state(tree)
    charter = kit_charter()
    change = rs.recharter(tree.og.to_json(), ctx.unit_id, {**charter.model_dump(), "customer": "Package users"})
    poll = diagnosis.poll
    submitted = False

    def start_change(unit):
        nonlocal submitted
        if not submitted:
            assert protocol.submit(unit, change)
            assert "observation" in state
            submitted = True
        return poll(unit)

    monkeypatch.setattr(diagnosis, "poll", start_change)
    status, detail, *_ = after_charter(ctx, charter)
    assert status == UnitStatus.done, detail
    assert submitted and "observation" not in state
    assert tree.og.history[-1]["op"] == "recharter"


def test_split_evaluator_calls_are_charged_to_restructuring(root):
    ctx, _ = root(duo_handlers(), budget=8)
    ctx.options["goal"] = DUO_GOAL
    ctx.run_dir.joinpath("charter.json").write_text(duo_charter().model_dump_json(), encoding="utf-8")
    tree = tree_of(ctx)
    ctx.owns = [*DUO_FILES["calc"], *DUO_FILES["words"]]
    tree.og = OrgGraph(ctx.unit_id)
    tree.og.update(ctx.unit_id, owns=list(ctx.owns))

    plan = protocol._evaluate_split(ctx, rs.split(tree.og.to_json(), ctx.unit_id))
    assert len(plan.add) == 2
    events = read_events(ctx.log.path)
    calls = [e for e in events if e.type == "call_started"]
    assert [(e.data["purpose"], e.data["role"]) for e in calls] == [
        ("restructure", role) for role in ("activity_modeller", "driver_labeller", "parent", "contract_writer")]
    assert loadmeter.restructuring(events)["calls"] == 4


def test_split_runs_new_children_with_the_reserved_shares_and_keeps_checked_work(running, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from kernel.guard import EscapeWatch

    ctx, _, _ = running
    # Move both fixtures out of the way. This unfolding's parent now has two unassigned activities.
    for cid in ("c1", "c2"):
        ctx.ledger.release(f"carve:{cid}#1")
        ctx.tree.finished(ctx.org.uid(cid))
        ctx.org.og.units.pop(ctx.org.uid(cid))
    ctx.org.specs.clear()
    ctx.org.live.clear()
    ctx.org.registry = Registry([], ctx.run_dir / "interfaces" / "registry.json")
    ctx.org.og.channels.clear()
    ctx.org.watch = EscapeWatch(ctx.sandbox.work, ctx.run_dir, ctx.log.path.parent, ctx.run_id,
                                {"orggraph.json": ctx.org.og.matches_file,
                                 "functions.json": table_of(ctx).matches_file,
                                 "interfaces/registry.json": ctx.org.registry.matches_file}, skip=("children/",))
    write_files(ctx.sandbox.work, {"history.txt": "already done\n"})
    ctx.org.watch.merged({"history.txt": (ctx.sandbox.work / "history.txt").read_bytes()})
    groups = [{"cid": f"s{i}", "title": part, "owns": list(DUO_FILES[part]), "activities": [f"A{i}"],
               "done_checks": [f"dc{i}"], "budget_usd": 1.5} for i, part in enumerate(("calc", "words"), 1)]
    # Let the split's original cooldown expire before the rollback.
    clock = SimpleNamespace(now=0.0)
    fake_time = SimpleNamespace(time=lambda: clock.now, monotonic=lambda: clock.now)
    monkeypatch.setattr(protocol, "time", fake_time)
    monkeypatch.setattr(oscillation, "time", fake_time)

    def measure(*_):
        if {"s1", "s2"} <= ctx.org.completed:
            clock.now = oscillation.limits()["cooldown_s"] + 1
            return 1.0
        return 0.0

    monkeypatch.setattr(protocol, "measure", measure)
    monkeypatch.setattr(protocol, "WINDOW_S", 600)
    plan = rs.split(ctx.org.og.to_json(), ctx.unit_id, groups, "overload")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    assert ctx.ledger.held_usd() == pytest.approx(3)
    assert total(ctx.ledger) == pytest.approx(8)
    specs = protocol.pending_specs(ctx, ctx.org)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert ctx.org._run_children(specs, pool) == []
    assert total(ctx.ledger) == pytest.approx(8)
    assert ctx.ledger.spent_usd > 0
    assert ctx.org.og.history[-1]["op"] == "rollback"
    assert not ctx.org.og.children(ctx.unit_id)
    assert not ctx.org.specs
    assert set(checkpoint.manifest(ctx)) >= {*DUO_FILES["calc"], *DUO_FILES["words"], "history.txt"}
    assert not protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    assert read_events(ctx.log.path)[-1].data["rule"] == "split_merge_cooldown"
    ctx.tree = None
    assert oscillation.check(ctx, plan)[:2] == (False, "split_merge_cooldown")


def test_rollback_driven_by_health_events_after_a_merge(running, monkeypatch):
    """No stubbed score (audit S6): the survivor fails its audits twice after the merge, health
    raises repeated_audit_failures, and the observation restores the previous version."""
    ctx, children, _ = running
    calc, words = children["calc"], children["words"]
    monkeypatch.setattr(protocol, "measure", None)
    plan = rs.merge(ctx.org.og.to_json(), words.unit_id, calc.unit_id, "idle")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    assert protocol._state(ctx.tree)["observation"].baseline == 0
    for round_ in range(2):  # the survivor's audits fail twice in the window after the change
        calc.log.ours("check_result", "missing result", passed=False, round=round_, name="done_checks")
        calc.log.ours("audit_verdict", "FAIL", passed=False, round=round_)
    import time
    from kernel import health
    later = time.time() + 10  # past the health poll cadence, inside the window
    monkeypatch.setattr(health, "_now", lambda: later)
    assert protocol.observe(ctx, force=True)
    assert words.unit_id in ctx.org.og.units and ctx.org.og.history[-1]["op"] == "rollback"
    [rolled] = [e for e in read_events(ctx.log.path) if e.type == "restructure_rolled_back"]
    assert rolled.data["previous"] == 0 and rolled.data["score"] >= 1
    assert any(e.type == "health_signal" and e.data["signal"] == "repeated_audit_failures"
               and e.data["unit_id"] == calc.unit_id for e in read_events(ctx.log.path))
    assert total(ctx.ledger) == pytest.approx(8)


def test_narrowed_interface_rights_block_the_units_next_proposal(running):
    from kernel.functions import guarded_interface_proposal
    ctx, children, _ = running
    calc = children["calc"]
    table = table_of(ctx)
    proposed = []
    calc.escalate = guarded_interface_proposal(calc, lambda *a: proposed.append(a) or (True, "ok", None))
    plan = rs.adjust_rights(table.rows, calc.unit_id, "interface_changes", "never", "reports disagree")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    ok, why, _ = calc.escalate(calc.unit_id, None, {"name": "slug", "change": "add a flag"})
    assert not ok and "may not request" in why and not proposed
    assert any(e.type == "guard_blocked" and e.data.get("unit_id") == calc.unit_id
               for e in read_events(ctx.log.path))


@pytest.mark.parametrize("worsens", [False, True])
def test_split_and_observation_survive_a_human_pause(tmp_path, monkeypatch, worsens):
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "guard_roots", lambda: [])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda path: None)
    engine = FakeEngine(config.LOGS, default_handlers())
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: engine)
    monkeypatch.setattr(protocol, "WINDOW_S", 600)
    monkeypatch.setattr(protocol, "measure", lambda *_: float(worsens and bool(engine.starts)))
    run_queue = Delegation.run_queue
    submitted = []
    paths = [p for files in FILES.values() for p in files]

    def split_before_work(delegation):
        ctx = delegation.ctx
        if not submitted:
            # Give the delegate source a running assignment in the org graph.
            tree = tree_of(ctx)
            tree.og = run_graph(ctx)
            tree.og.update(ctx.unit_id, owns=paths, budget={"carved_usd": ctx.ledger.budget_usd})
            delegation.watch.kernel_files["orggraph.json"] = tree.og.matches_file
            plan = rs.split(tree.og.to_json(), ctx.unit_id, [
                {"cid": "money", "owns": [*FILES["T1"], *FILES["T3"]], "done_checks": ["dc1", "dc3"],
                 "budget_usd": 0.8},
                {"cid": "text", "owns": list(FILES["T2"]), "done_checks": ["dc2"], "budget_usd": 0.8},
            ], "separate the two paths")
            assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
            submitted.append(plan.id)
            alarms.ask_human(ctx, "Continue with the split?", source="alarm")
        run_queue(delegation)

    monkeypatch.setattr(Delegation, "run_queue", split_before_work)
    paused = unit_runner.run_unit(goal=GOAL, mode="delegate", check=False)
    assert paused.status == UnitStatus.needs_human, paused.detail
    run_dir = config.RUNS / paused.run_id
    saved = json.loads((run_dir / "unit.json").read_text(encoding="utf-8"))
    state = saved["checkpoint"]["restructure"]
    root_id = saved["unit_id"]
    assert not saved["checkpoint"]["delegate"]["plan"]["tasks"]
    assert [sp["cid"] for sp in state["pending"][root_id]["specs"]] == ["money", "text"]
    assert set(state["tasks"]) == {f"{root_id}.money", f"{root_id}.text"}
    assert state["observation"]["plan_id"] == submitted[0]
    assert state["observation"]["baseline"] == 0
    assert state["observation"]["due_at"] > 0
    assert not engine.starts

    resumed = unit_runner.answer_unit(paused.run_id, "Continue with both children.")
    assert resumed.status == UnitStatus.done, resumed.detail
    ev = read_events(config.LOGS / f"{paused.run_id}.events.jsonl")
    workers = {(e.task_id, e.unit_id) for e in ev if e.type == "call_started" and e.data["purpose"] == "task"}
    assert workers == {("T1", f"{root_id}.money"), ("T2", f"{root_id}.text"), ("T3", f"{root_id}.money")}
    assert sorted(engine.starts) == ["T1", "T2", "T3"]
    rolled_back = [e.data["plan_id"] for e in ev if e.type == "restructure_rolled_back"]
    assert rolled_back == (submitted if worsens else [])
    graph = json.loads((run_dir / "orggraph.json").read_text(encoding="utf-8"))
    assert graph["history"][-1]["op"] == ("rollback" if worsens else "split")
    assert all((run_dir / "final" / p).is_file() for p in paths)


def test_a_change_the_cooldown_refuses_asks_no_human(running):
    """Audit M1: the oscillation limits run before the authority rules, so a goal-changing re-charter
    inside a cooldown is refused without queuing a question for the human."""
    import time as _time
    ctx, children, _ = running
    calc = children["calc"]
    oscillation.record(ctx, rs.adjust_rights(table_of(ctx).rows, calc.unit_id, "interface_changes", "never", "x"),
                       _time.time())
    plan = rs.recharter(ctx.org.og.to_json(), calc.unit_id, {"goal": "Build something else entirely"}, "new goal")
    assert not protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    checked = [e.data for e in read_events(ctx.log.path) if e.type == "restructure_checked"]
    assert [c["stage"] for c in checked] == ["protocol"] and checked[0]["rule"] == "restructure_cooldown"
    assert not alarms.pending(ctx)


def test_a_split_is_measured_only_once_its_new_units_have_evidence(running, monkeypatch):
    """A fixed-time sample judged a split before its new children had done any work (a slow
    machine started them late), so a split that made things worse was kept. Units the change
    created must each finish or be audited enough times first; changes to existing units are not held."""
    ctx, children, _ = running
    monkeypatch.setattr(protocol, "measure", None)
    calc, words = children["calc"], children["words"]
    split = SimpleNamespace(add=[{"unit_id": calc.unit_id}, {"unit_id": words.unit_id}])
    change = SimpleNamespace(plan=split, applied_at=time.time() - 1, tree=ctx.tree, ctx=ctx)
    ready = lambda: protocol._Change.exercised(change)  # noqa: E731
    assert not ready()
    for round_ in range(2):
        calc.log.ours("audit_verdict", "FAIL", passed=False, round=round_)
    assert not ready()  # words has not been audited yet
    words.log.ours("unit_finished", "done", status="done")
    assert ready()
    change.plan = SimpleNamespace(add=[])
    change.applied_at = time.time()
    assert ready()  # a change to existing units uses the plain window
    change.plan, change.applied_at = split, time.time() - protocol.EXERCISE_CAP * protocol._window()
    assert ready()  # a unit that never reaches an audit stops holding the measurement


def test_activity_reassign_moves_its_done_checks_and_a_pro_rata_share(running):
    """Audit M5: an activity moves with the done checks it delivers and its share of the source's money.
    The plan records the money moved; undo restores both."""
    from kernel.activities import Activity, ActivityGraph

    ctx, children, scores = running
    calc, words = children["calc"], children["words"]
    org, graph = ctx.org, ctx.org.og
    words_charter, calc_charter = org.specs["c2"].charter, org.specs["c1"].charter
    dc3 = type(words_charter.done_checks[0]).model_validate(
        {"id": "dc3", "test_idea": "slug keeps digits", "source_trace": DUO_SRC["words"]})
    words_charter.done_checks.append(dc3)
    graph.update(words.unit_id, activities=["A2", "A3"], done_checks=["dc2", "dc3"])
    act = lambda aid, dcs: Activity(id=aid, name=aid, outputs=[], done_checks=dcs, touches=[],
                                    source_trace=DUO_SRC["words"])
    org.decision.ag = ActivityGraph(activities=[act("A1", ["dc1"]), act("A2", ["dc2"]), act("A3", ["dc3"])])
    words.ledger.add("work", "work", 0.2, {}, 1)

    plan = rs.reassign(graph.to_json(), "A3", "activity", words.unit_id, calc.unit_id, [], "balance")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    assert [d.id for d in words_charter.done_checks] == ["dc2"]
    assert [d.id for d in calc_charter.done_checks] == ["dc1", "dc3"]
    assert graph.units[words.unit_id]["done_checks"] == ["dc2"]
    assert graph.units[calc.unit_id]["done_checks"] == ["dc1", "dc3"]
    assert graph.units[calc.unit_id]["activities"] == ["A1", "A3"]
    # Half of its done checks moved, so half of what words had left (1.8) moves with them.
    assert words.ledger.left_usd() == pytest.approx(0.9) and calc.ledger.left_usd() == pytest.approx(2.9)
    assert org.specs["c1"].usd == pytest.approx(2.9) and org.specs["c2"].usd == pytest.approx(1.1)
    assert graph.units[calc.unit_id]["budget"]["carved_usd"] == pytest.approx(2.9)
    assert graph.units[words.unit_id]["budget"]["carved_usd"] == pytest.approx(1.1)
    applied = [e.data for e in read_events(ctx.log.path) if e.type == "restructure_applied"][-1]
    [money] = [m for m in applied["plan"]["moves"] if m["kind"] == "budget"]
    assert (money["from"], money["to"], money["share"]) == (words.unit_id, calc.unit_id, 0.5)
    assert money["item"] == pytest.approx(0.9)
    assert total(ctx.ledger) == pytest.approx(8)

    rollback(ctx, scores)
    assert [d.id for d in words_charter.done_checks] == ["dc2", "dc3"]
    assert [d.id for d in calc_charter.done_checks] == ["dc1"]
    assert words.ledger.left_usd() == pytest.approx(1.8) and calc.ledger.left_usd() == pytest.approx(2.0)
    assert graph.units[words.unit_id]["done_checks"] == ["dc2", "dc3"]
    assert graph.units[calc.unit_id]["budget"]["carved_usd"] == pytest.approx(2.0)


@pytest.mark.parametrize("answer", ["Yes, go ahead.", "ok", "approve", "y"])
def test_any_plain_approval_applies_the_plan(running, answer):
    ctx, children, _ = running
    charter = ctx.org.specs["c1"].charter
    goal = f"Focus on the calculation. {DUO_SRC['calc']}."
    plan = rs.recharter(ctx.org.og.to_json(), children["calc"].unit_id, {"goal": goal})
    assert not protocol.submit(ctx, plan)
    [question] = alarms.pending(ctx)
    assert question["structural_version"] == ctx.org.og.structural_version
    alarms.answered(ctx, [question], answer)
    assert charter.goal == goal
    assert read_events(ctx.log.path)[-1].type == "restructure_applied"


@pytest.mark.parametrize("answer", ["no", "yes but only the tests", "not yet", "approve?", "maybe", ""])
def test_a_negative_or_ambiguous_answer_refuses_the_plan(running, answer):
    ctx, children, _ = running
    charter = ctx.org.specs["c1"].charter
    original = charter.goal
    plan = rs.recharter(ctx.org.og.to_json(), children["calc"].unit_id,
                        {"goal": f"Focus on the calculation. {DUO_SRC['calc']}."})
    assert not protocol.submit(ctx, plan)
    alarms.answered(ctx, alarms.pending(ctx), answer)
    assert charter.goal == original
    last = read_events(ctx.log.path)[-1]
    assert last.type == "restructure_checked" and last.data["rule"] == "human_refused"


def test_an_approval_after_the_structure_changed_is_not_applied(running):
    """S4 gap: the question carries the org graph version it was asked at. A later structural change
    makes the stored plan stale, so a "yes" refuses it instead of applying it to the new structure."""
    ctx, children, _ = running
    calc, words = children["calc"], children["words"]
    charter = ctx.org.specs["c1"].charter
    original = charter.goal
    plan = rs.recharter(ctx.org.og.to_json(), calc.unit_id, {"goal": f"Focus on the calculation. {DUO_SRC['calc']}."})
    assert not protocol.submit(ctx, plan)
    [question] = alarms.pending(ctx)
    asked = question["structural_version"]
    other = rs.adjust_rights(table_of(ctx).rows, words.unit_id, "interface_changes", "never", "meanwhile")
    assert protocol.submit(ctx, other, decided_by=ctx.unit_id)
    protocol._state(ctx.tree).pop("observation", None)  # nothing else would stop the stale plan
    assert ctx.org.og.structural_version != asked
    alarms.answered(ctx, [question], "yes")
    assert charter.goal == original
    last = read_events(ctx.log.path)[-1]
    assert last.type == "restructure_checked" and last.data["rule"] == "structure_changed"
    assert last.data["passed"] is False


def test_a_merge_into_the_parent_pauses_only_the_merged_unit_and_the_parent(running, monkeypatch):
    """Audit M2: siblings of the merged unit keep running. A sibling's call in flight doesn't hold up the
    pause (it would wait for it if the parent's whole subtree were paused)."""
    ctx, children, scores = running
    calc, words = children["calc"], children["words"]
    st = checkpoint._state(ctx.tree)
    with st["cond"]:
        st["inflight"][calc.unit_id] += 1  # calc is mid-call throughout
    pause = checkpoint.pause
    monkeypatch.setattr(checkpoint, "pause", lambda c, reason, **kw: pause(c, reason, **{**kw, "timeout_s": 5}))
    seen = []
    transfer = protocol._Change.transfer

    def watched(change):
        seen.append({u.unit_id: checkpoint.is_paused(u) for u in (ctx, calc, words)})
        return transfer(change)

    monkeypatch.setattr(protocol._Change, "transfer", watched)
    plan = rs.merge(ctx.org.og.to_json(), words.unit_id, None, "fold words into the parent")
    assert protocol.submit(ctx, plan, decided_by=ctx.unit_id)
    assert seen == [{ctx.unit_id: True, calc.unit_id: False, words.unit_id: True}]
    paused = {e.data["unit_id"]: e.data["subtree"] for e in read_events(ctx.log.path) if e.type == "unit_paused"}
    assert paused == {ctx.unit_id: False, words.unit_id: True}
    assert not checkpoint.is_paused(ctx) and not checkpoint.is_paused(words)
    rollback(ctx, scores)  # the rollback pauses the same two
    with st["cond"]:
        st["inflight"][calc.unit_id] -= 1


def test_quality_spot_check_runs_pytest_outside_the_merge_lock(running, monkeypatch):
    """Audit S7: the spot check's pytest doesn't hold merge_lock. If the parent's work changes while
    it runs, the check is stale and runs again before the merge."""
    import threading
    from kernel.guard import EscapeWatch
    from sandbox import manager

    ctx, children, _ = running
    org, calc = ctx.org, children["calc"]
    assert protocol.submit(ctx, rs.adjust_rights(table_of(ctx).rows, calc.unit_id, "quality_bar", "never"))
    org.watch = EscapeWatch(ctx.sandbox.work, ctx.run_dir, ctx.log.path.parent, ctx.run_id,
                            {"orggraph.json": org.og.matches_file}, skip=("children/",))
    free = []
    real = manager.safe_pytest

    def probe(*args, **kwargs):
        got = []

        def try_lock():  # an RLock is released by the thread that took it
            got.append(org.merge_lock.acquire(blocking=False))
            if got[0]:
                org.merge_lock.release()
        t = threading.Thread(target=try_lock)
        t.start()
        t.join()
        free.append(got[0])
        if len(free) == 1:  # another merge lands meanwhile
            note = {"NOTES.md": b"merged meanwhile\n"}
            with org.watch.lock:
                (ctx.sandbox.work / "NOTES.md").write_bytes(note["NOTES.md"])
                org.watch.merged(note)
        return real(*args, **kwargs)

    monkeypatch.setattr(manager, "safe_pytest", probe)
    claims = {"checks": [{"name": "done_checks", "passed": True}]}
    files = {path: body.encode() for path, body in DUO_FILES["calc"].items()}
    report = ChildResult("c1", calc.unit_id, UnitStatus.done, None, claims, changes=files)
    assert org._handle(report) is None and report.status == UnitStatus.done
    assert free == [True, True]
    checks = [e.data["passed"] for e in read_events(ctx.log.path) if e.type == "spot_check"]
    assert checks == [True, True]
    assert (ctx.sandbox.work / "calc/ops.py").read_bytes() == files["calc/ops.py"]
