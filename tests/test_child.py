"""Stage 3, step 1: child units. Kernel-enforced limits: carved budget, slice, depth, cancel."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from kernel import config
from kernel.charter import Charter
from kernel.child import ChildSpec, run_child
from kernel.guard import Guard
from kernel.ledger import Ledger
from kernel.tasks import goal_task
from kernel.unit import UnitStatus
from kernel.unit_runner import Ctx, UnitStop
from log.events import EventLog, read_events
from sandbox.manager import LocalSandbox
from tests.delegate_fakes import CHARTER, FILES, GOAL, default_handlers, write_files
from tests.stage3_fakes import root  # noqa: F401  (fixture)


@pytest.fixture
def parent(root):
    return root


def text_charter() -> Charter:
    dc = {**CHARTER["done_checks"][1], "id": "dc2"}
    return Charter.model_validate({**CHARTER, "goal": "part of: " + GOAL, "budget": {}, "done_checks": [dc],
                                   "transformation": "kit/text.py with slug"})


def spec(usd=0.8, owns=("kit/text.py", "tests/test_text.py"), mode="execute"):
    return ChildSpec("c1", text_charter(), list(owns), usd, 30, title="text", mode=mode,
                     sources=[CHARTER["done_checks"][1]["source_trace"]])


def worker_writes(files):
    def h(spec_, n, emit):
        write_files(Path(spec_.workdir), files)
        return {"status": "done", "summary": "did it", "claims": ["slug"]}
    return h


def of(events, t):
    return [e for e in events if e.type == t]


def test_carved_budget_is_held_then_what_is_not_spent_goes_back(parent):
    ctx, eng = parent(default_handlers(worker_result=worker_writes(FILES["T2"])))
    r = run_child(ctx, spec(usd=0.8))
    assert r.status == UnitStatus.done, r.detail
    assert r.spent_usd == pytest.approx(0.06)  # worker 0.05 + reviewer 0.01
    assert ctx.ledger.spent_usd == pytest.approx(0.06) and not ctx.ledger.reserved
    ev = read_events(ctx.log.path)
    carved, ret = of(ev, "budget_carved")[0], of(ev, "budget_returned")[0]
    assert carved.data["usd"] == 0.8 and ret.data["returned"] == pytest.approx(0.74)
    assert sorted(r.changes) == ["kit/text.py", "tests/test_text.py"]
    child_events = [e for e in ev if e.unit_id == r.unit_id]
    assert child_events and all(e.parent_unit_id == ctx.unit_id for e in child_events)
    assert of(ev, "unit_created")[0].data["owns"] == ["kit/text.py", "tests/test_text.py"]
    from log.units import fold_unit
    root = fold_unit(ev)
    assert root["unit_id"] == ctx.unit_id and not root["calls"]  # the child's calls aren't the root's
    kid = root["children"][0]
    assert kid["unit_id"] == r.unit_id and kid["parent_unit_id"] == ctx.unit_id and kid["status"] == "done"
    assert root["org"]["children"][r.unit_id]["returned_usd"] == pytest.approx(0.74)
    # the slice, as permission rules: only its own files, never a bare Edit/Write
    work = next(s for s in eng.specs if s.json_schema["title"] == "worker_result")
    assert "Edit(./kit/text.py)" in work.tools and "Edit" not in work.tools and "Write" not in work.tools


def test_a_child_can_not_spend_past_its_carve_out(parent, monkeypatch):
    from kernel import mode as mode_mod
    cfg = mode_mod.unfold_config()
    monkeypatch.setattr(mode_mod, "unfold_config", lambda: {**cfg, "min_child_usd": 0.01})  # the ledger, not B2
    ctx, _ = parent(default_handlers(worker_result=worker_writes(FILES["T2"])))
    r = run_child(ctx, spec(usd=0.055))  # the worker costs 0.05: nothing useful is left for the review
    assert r.status == UnitStatus.over_budget
    assert ctx.ledger.spent_usd == pytest.approx(0.05) and ctx.ledger.spent_usd <= 0.055
    assert not r.changes  # nothing merged from a child that didn't finish


def test_a_parent_can_not_carve_more_than_it_has(parent):
    ctx, eng = parent(budget=0.5)
    r = run_child(ctx, spec(usd=0.8))
    assert r.status == UnitStatus.budget_short and "doesn't fit" in r.detail
    assert not eng.specs


def test_a_child_writing_outside_its_slice_is_blocked_and_nothing_merges(parent):
    ctx, _ = parent(default_handlers(worker_result=worker_writes({**FILES["T2"], "kit/money.py": "x = 1\n"})))
    r = run_child(ctx, spec())
    assert r.status == UnitStatus.guard_blocked and not r.changes
    block = next(e for e in read_events(ctx.log.path) if e.type == "guard_blocked")
    assert block.data["kind"] == "slice" and "kit/money.py" in block.data["problems"][0]
    assert block.unit_id == r.unit_id


def test_a_child_editing_the_registry_is_blocked(parent):
    ctx, _ = parent(default_handlers(worker_result=worker_writes({**FILES["T2"], "interfaces/registry.json": "{}"})))
    r = run_child(ctx, spec(), registry=b'{"version": 1, "interfaces": []}')
    assert r.status == UnitStatus.guard_blocked
    assert "interfaces/registry.json" in r.detail


def test_a_child_at_max_depth_can_not_unfold(parent):
    from kernel.tree import RunTree
    ctx, eng = parent()
    ctx.tree = RunTree(ctx, {"max_depth": 1})  # the child would be at depth 1 = max: no unfolding below it
    r = run_child(ctx, spec(mode="unfold"))
    assert r.status == UnitStatus.guard_blocked and "depth limit" in r.detail
    block = next(e for e in read_events(ctx.log.path) if e.type == "guard_blocked")
    assert block.data["kind"] == "depth"
    assert not [s for s in eng.specs if s.json_schema["title"] in ("plan", "worker_result")]


def test_a_unit_at_max_depth_can_not_create_children(parent):
    from kernel.tree import RunTree
    ctx, _ = parent(depth=1)
    ctx.tree = RunTree(ctx, {"max_depth": 1})
    with pytest.raises(UnitStop):
        run_child(ctx, spec())


def test_stopping_the_parent_stops_its_children(parent):
    holder = {}

    def worker(spec_, n, emit):
        holder["ctx"].cancel.set()  # the parent stops while the child's worker runs
        return worker_writes(FILES["T2"])(spec_, n, emit)
    ctx, eng = parent(default_handlers(worker_result=worker))
    holder["ctx"] = ctx
    r = run_child(ctx, spec())
    assert r.status == UnitStatus.cancelled
    assert not [s for s in eng.specs if s.json_schema["title"] == "review"]  # its next call was refused
    assert not ctx.ledger.reserved  # the carve-out came back
