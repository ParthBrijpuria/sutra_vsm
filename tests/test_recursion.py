"""Stage 4: recursion in the kernel. Step 1 guards (depth, unit caps, nested carves, cancel at
every depth) and, below, lazy recursion and variety control over a fake 3-level run."""

from __future__ import annotations

import pytest

from kernel.child import run_child
from kernel.tree import RunTree, tree_of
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
    assert r.status == UnitStatus.over_budget and "doesn't fit" in r.detail
    assert not of(ctx, "budget_carved")


def test_cancel_at_the_root_reaches_every_depth_and_kills_processes(root):
    ctx, _ = root()
    tree = tree_of(ctx)
    killed = []

    class Kid:
        def __init__(self, n):
            self.sandbox = self
            self.n = n

        def executor(self):
            return self

        def kill_all(self):
            killed.append(self.n)
            return 1
    tree.live.update({"u.c1": Kid(1), "u.c1.c1": Kid(2), "u.c1.c2": Kid(3)})  # a child and two grandchildren
    tree.cancel_all(ctx.unit_id, "test")
    tree.cancel_all(ctx.unit_id, "again")  # logged once
    assert ctx.cancel.is_set() and sorted(killed) == [1, 2, 3]
    ev = of(ctx, "cancel_propagated")
    assert len(ev) == 1 and {"u.c1.c1", "u.c1.c2"} <= set(ev[0].data["units"]) and ev[0].data["killed"] == 3


def test_paths_and_depths_are_recorded_for_nested_units(root):
    ctx, _ = root()
    tree = RunTree(ctx, {"max_depth": 3})
    assert tree.admit(ctx.unit_id, "u.c1", 1) is None
    assert tree.admit("u.c1", "u.c1.c2", 2) is None
    assert tree.path("u.c1.c2") == [ctx.unit_id, "u.c1", "u.c1.c2"]
    assert tree.admit("u.c1.c2", "u.c1.c2.c1", 4)[0] == "depth"
