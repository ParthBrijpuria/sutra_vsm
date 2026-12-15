"""Stage 4: recursion in the kernel. Step 1 guards (depth, unit caps, nested carves, cancel at
every depth) and, below, lazy recursion and variety control over a fake 3-level run."""

from __future__ import annotations

import pytest

from kernel.child import run_child
from kernel.tree import CancelScope, RunTree, tree_of
from kernel.unit import UnitStatus
from kernel.unit_runner import UnitStop
from log.events import read_events
from tests.delegate_fakes import FILES, default_handlers
from tests.stage3_fakes import root  # noqa: F401  (fixture)
from tests.test_child import spec, worker_writes


def of(ctx, t):
    return [e for e in read_events(ctx.log.path) if e.type == t]


# --- step 1: guards ---------------------------------------------------------------------------

def test_a_unit_past_max_depth_is_never_made(root):
    ctx, eng = root(depth=2)
    ctx.tree = RunTree(ctx, {"max_depth": 2})
    with pytest.raises(UnitStop) as stop:
        run_child(ctx, spec())
    assert "depth limit" in stop.value.reason
    block = of(ctx, "guard_blocked")[0].data
    assert block["kind"] == "depth" and "max depth 2" in block["reason"]
    assert not eng.specs  # nothing was called


def test_the_unit_cap_blocks_the_next_unit_and_counts_a_retry_once(root):
    ctx, _ = root(default_handlers(worker_result=worker_writes(FILES["T2"])), budget=3.0)
    ctx.tree = RunTree(ctx, {"max_units": 2})  # the root plus one
    first = run_child(ctx, spec())
    assert first.status == UnitStatus.done, first.detail
    again = run_child(ctx, spec())  # same unit id (a retry): not a new unit
    assert again.status == UnitStatus.done, again.detail
    other = spec()
    other.cid = "c2"
    r = run_child(ctx, other)
    assert r.status == UnitStatus.guard_blocked and r.detail.startswith("units:")
    assert of(ctx, "guard_blocked")[-1].data["kind"] == "units"
    assert not ctx.ledger.reserved and len(of(ctx, "budget_carved")) == 2  # the blocked one never got money


def test_the_live_unit_cap_blocks_while_too_many_units_run(root):
    ctx, _ = root()
    ctx.tree = RunTree(ctx, {"max_live_units": 1})  # only the root may run
    r = run_child(ctx, spec())
    assert r.status == UnitStatus.guard_blocked and "running now" in r.detail


def test_a_nested_carve_comes_out_of_the_parents_carve_never_the_run_pool(root):
    ctx, _ = root(budget=5.0, depth=1)  # a child unit with $5 carved for it
    ctx.ledger.budget_usd = 0.6  # ... of which only $0.6 is its own
    r = run_child(ctx, spec(usd=0.8))  # its child asks for more than it has
    assert r.status == UnitStatus.budget_short and "doesn't fit" in r.detail
    assert not of(ctx, "budget_carved")


def test_cancel_at_the_root_reaches_every_depth_and_kills_processes(root):
    ctx, _ = root()
    tree = tree_of(ctx)
    killed = []

    class Kid:
        def __init__(self, n, parent):
            self.sandbox = self
            self.n = n
            self.cancel = CancelScope(parent.cancel)

        def executor(self):
            return self

        def kill_all(self):
            killed.append(self.n)
            return 1
    child = Kid(1, ctx)
    tree.live.update({"u.c1": child, "u.c1.c1": Kid(2, child), "u.c1.c2": Kid(3, child)})
    tree.cancel_all(ctx.unit_id, "test")
    tree.cancel_all(ctx.unit_id, "again")  # logged once
    assert ctx.cancel.is_set() and sorted(killed) == [1, 2, 3]
    assert all(c.cancel.is_set() for c in tree.live.values())
    ev = of(ctx, "cancel_propagated")
    assert len(ev) == 1 and {"u.c1.c1", "u.c1.c2"} <= set(ev[0].data["units"]) and ev[0].data["killed"] == 3
    assert ev[0].data["scope"] == ctx.unit_id


def test_paths_and_depths_are_recorded_for_nested_units(root):
    ctx, _ = root()
    tree = RunTree(ctx, {"max_depth": 3})
    assert tree.admit(ctx.unit_id, "u.c1", 1) is None
    assert tree.admit("u.c1", "u.c1.c2", 2) is None
    assert tree.path("u.c1.c2") == [ctx.unit_id, "u.c1", "u.c1.c2"]
    assert tree.admit("u.c1.c2", "u.c1.c2.c1", 4)[0] == "depth"


# --- step 2: lazy recursion (fake 3-level run) ------------------------------------------------

def _tri(root, monkeypatch, budget=8.0, max_depth=3, **handlers):
    from tests.stage4_fakes import TRI_GOAL, deep_config, tri_handlers
    deep_config(monkeypatch)
    ctx, eng = root(tri_handlers(**handlers), budget=budget)
    ctx.options["goal"] = TRI_GOAL
    ctx.task.limits.delegate_min_checks = 2  # the fake charters are tiny
    ctx.ledger.budget_turns = 120  # one mode: every unit also makes a choose call (2 fake turns), 3 levels deep
    ctx.tree = RunTree(ctx, {"max_depth": max_depth})
    return ctx, eng


def _after(ctx):
    from kernel.unit_runner import after_charter
    from tests.stage4_fakes import tri_charter
    try:
        return after_charter(ctx, tri_charter())
    finally:
        assert not ctx.ledger.reserved, ctx.ledger.reserved
        assert ctx.ledger.spent_usd <= ctx.ledger.budget_usd + 1e-9


def test_a_child_that_finds_a_decoupled_slice_unfolds_a_second_level(root, monkeypatch):
    ctx, eng = _tri(root, monkeypatch)
    status, detail, *_ = _after(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    made = {e.data["unit_id"]: e.data for e in ev if e.type == "unit_created"}
    u = ctx.unit_id
    assert {f"{u}.c1", f"{u}.c2", f"{u}.c1.c1", f"{u}.c1.c2"} <= set(made)
    assert made[f"{u}.c1.c2"]["depth"] == 2 and made[f"{u}.c1.c2"]["path"] == [u, f"{u}.c1", f"{u}.c1.c2"]
    # the calc child decided on its own slice: its own activity model and evaluator
    dec = {e.unit_id: e.data for e in ev if e.type == "unfold_decision"}
    assert dec[f"{u}.c1"]["chosen"] == "unfold" and dec[f"{u}.c1"]["inputs"]["depth_left"] == 2
    grand = {c["cid"]: c["owns"] for c in next(c for c in dec[f"{u}.c1"]["candidates"] if c.get("chosen"))["children"]}
    assert any("calc/add/ops.py" in o for o in grand["c1"]) and any("calc/mul/ops.py" in o for o in grand["c2"])
    work = ctx.sandbox.work
    for f in ("calc/add/ops.py", "calc/mul/ops.py", "words/text.py"):
        assert (work / f).is_file(), f
    # one run-wide org graph holds all three levels
    og = ctx.org.og
    assert og.units[f"{u}.c1.c1"]["parent"] == f"{u}.c1" and og.units[f"{u}.c1.c1"]["depth"] == 2
    assert og.units[f"{u}.c1"]["actors"] == [f"{u}.c1.c1", f"{u}.c1.c2"]  # TASCOI (M3): its children
    # conservation across 3 levels: every carve settles; each parent books what its children spent
    ret = [e.data for e in ev if e.type == "budget_returned"]
    assert all(abs(r["carved"] - r["spent"] - r["returned"]) < 1e-6 or r["over_usd"] for r in ret)
    total_calls = sum(e.data.get("cost_usd") or 0 for e in ev if e.type == "call_finished")
    assert abs(ctx.ledger.spent_usd - total_calls) < 1e-6  # every call's cost lands once in the root's ledger
    # step 3, variety: the root reads only its children's compact reports, never the grandchildren's
    import json
    rep = next(e.data["report"] for e in ev if e.type == "child_report" and e.data["unit_id"] == f"{u}.c1")
    assert rep["subtree"]["children"] == 2 and len(json.dumps(rep)) < 3000
    assert ".c1.c" not in json.dumps(rep)  # no grandchild ids reach the root
    pc = [e.data for e in ev if e.type == "parent_context"]
    root_pc = [p for p in pc if p["unit_id"] == u]
    assert root_pc and {p["unit_id"] for p in pc} == {u, f"{u}.c1"}
    assert max(p["prompt_tokens"] for p in root_pc) < 1500  # a fixed bound, whatever the tree below does
    assert ctx.org.summary()["load"]["parents"][f"{u}.c1"]["depth"] == 1
    # the same run: the words child has a small slice, so it executes without modelling
    words = f"{ctx.unit_id}.c2"
    assert all(not e.data["inputs"]["activity_model"] for e in ev if e.type == "unfold_decision" and e.unit_id == words)
    assert not [e for e in ev if e.type == "call_started" and e.unit_id == words and e.data.get("purpose") == "activities"]
    mode = next(e.data for e in ev if e.type == "work_mode_chosen" and e.unit_id == words)
    assert mode["mode"] == "execute"


def test_grandchild_failure_allows_sibling_to_finish_and_root_to_retry(root, monkeypatch):
    from threading import Event

    from adapters.base import Status
    from tests.stage4_fakes import tri_part, tri_worker

    branch_stopped = Event()
    write = tri_worker()

    def worker(spec, n, emit):
        part = tri_part(spec.prompt)
        if part == "add":
            return {}, Status.auth_error  # the nested failure rule refuses to retry this stop
        if part == "words":
            assert branch_stopped.wait(30), "the calc branch never stopped"
        return write(spec, n, emit)

    ctx, _ = _tri(root, monkeypatch, worker_result=worker)
    calc, words = f"{ctx.unit_id}.c1", f"{ctx.unit_id}.c2"

    def on_event(event):
        if event.type == "cancel_propagated" and event.data["by"] == calc:
            branch_stopped.set()

    ctx.log.listeners.append(on_event)
    status, detail, *_ = _after(ctx)
    assert status == UnitStatus.done, detail
    assert not ctx.cancel.is_set()
    assert ctx.org.results["c2"].status == UnitStatus.done
    assert ctx.org.results["c1"].status == UnitStatus.done
    assert any(e.data["unit_id"] == calc and e.data["action"] == "retry" for e in of(ctx, "child_decision"))
    stops = [e.data for e in of(ctx, "cancel_propagated")]
    assert [stop["scope"] for stop in stops] == [calc]
    assert words not in stops[0]["units"]


def test_a_units_own_test_folder_is_not_a_clash_between_its_candidate_children():
    """Live 7ae1c320: c2's bank and receipts activities both touched tests/c2/; the candidate was refused."""
    from kernel import drivers as drv, mode
    from kernel.activities import ActivityGraph
    from tests.delegate_fakes import act
    from tests.test_evaluator import rows_for
    owns = ["importers/", "tests/c2/"]
    ag = ActivityGraph.model_validate({"activities": [
        act("A1", "bank", ["dc1"], ["importers/bank/", "tests/c2/"], skills=("csv",), uncertainty="high"),
        act("A2", "receipts", ["dc2"], ["importers/receipts/", "tests/c2/"], skills=("regex",), uncertainty="high")]})
    rows, coupling = drv.compute(ag, drv.slice_base(owns))
    rows, _ = rows, coupling
    for r in rows:
        r["labels"] = {**drv.default_labels(ag)[r["id"]], "decision_load": "high"}
    d = mode.evaluate(ag, rows, coupling, {"goal": "g", "done_checks": [{"id": "dc1"}, {"id": "dc2"}]}, 8.0,
                      mode.unfold_config(), "unfold", depth_left=1, owns=owns)
    unfold = [c for c in d.candidates if c["kind"] == "unfold"]
    assert unfold and all(r["passed"] for c in unfold for r in c["rules"] if "own environment slice" in r["rule"])
    assert all("tests/c2/" not in ch["owns"] for c in unfold for ch in c["children"])


@pytest.mark.slow
def test_a_child_at_max_depth_never_gets_an_unfold_candidate(root, monkeypatch):
    ctx, eng = _tri(root, monkeypatch, max_depth=1)
    status, detail, *_ = _after(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    assert all(e.data["chosen"] != "unfold" for e in ev if e.type == "unfold_decision" and e.unit_id != ctx.unit_id)
    assert max(e.data["depth"] for e in ev if e.type == "unit_created") == 1
    bigger, _ = _tri(root, monkeypatch)
    assert _after(bigger)[0] == UnitStatus.done
    small_context = {e.data["purpose"]: e.data["prompt_tokens"] for e in of(ctx, "parent_context")
                     if e.unit_id == ctx.unit_id}
    big_context = {e.data["purpose"]: e.data["prompt_tokens"] for e in of(bigger, "parent_context")
                   if e.unit_id == bigger.unit_id}
    assert small_context and big_context == small_context
    # and the evaluator itself refuses: no depth left is a hard rule
    from kernel import mode
    from kernel.activities import ActivityGraph
    from tests.stage4_fakes import tri_activities, tri_charter
    from tests.test_evaluator import rows_for
    ag = ActivityGraph.model_validate(tri_activities(type("S", (), {"prompt": ""}), 0, None))
    rows, coupling = rows_for(ag)
    d = mode.evaluate(ag, rows, coupling, tri_charter().model_dump(), 8.0, mode.unfold_config(), "unfold",
                      depth_left=0)
    assert d.chosen != "unfold" and all(any(r["rule"] == "depth left" and not r["passed"] for r in c["rules"])
                                        for c in d.candidates if c["kind"] == "unfold")


def test_the_tree_is_reachable_by_run_id_until_the_run_closes(root):
    from kernel.tree import live_tree

    ctx, _ = root()
    tree = tree_of(ctx)
    assert live_tree(ctx.run_id) is tree
    tree.close()
    assert live_tree(ctx.run_id) is None
    tree.close()  # closing twice is harmless
