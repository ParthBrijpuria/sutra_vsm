"""Fake-run coverage for structural transfers and health-triggered rollback."""

from dataclasses import replace

import pytest

from kernel import alarms, checkpoint, protocol, restructure as rs, s5
from kernel.child import ChildResult, ChildSpec, carve, push_registry
from kernel.contracts import Registry
from kernel.delegate import Delegation
from kernel.functions import table_of
from kernel.ledger import Ledger
from kernel.mode import Decision
from kernel.org import Unfolding
from kernel.plan import Plan, TaskGraph, TaskSpec
from kernel.tree import CancelScope, tree_of
from kernel.unit import UnitStatus
from kernel.unit_runner import _audit
from log.events import read_events
from sandbox.manager import LocalSandbox
from tests.delegate_fakes import write_files
from tests.stage3_fakes import DUO_FILES, DUO_GOAL, DUO_SRC, duo_charter, duo_handlers, root  # noqa: F401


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
    monkeypatch.setattr(protocol, "measure", lambda *_: float({"s1", "s2"} <= ctx.org.completed))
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
