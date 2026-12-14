"""Stage 3 audit fixes (B1, B2, S1-S6, minor), offline with the fake engine."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

from kernel import mode as mode_mod
from kernel.child import REGISTRY_FILE, ChildSpec, limit_problems, run_child
from kernel.unit import UnitStatus
from kernel.unit_runner import UnitStop, after_charter
from log.events import read_events
from tests.delegate_fakes import CHARTER, write_files
from tests.stage3_fakes import (DUO_FILES, duo_charter, duo_handlers, duo_part, duo_worker, kit_charter,  # noqa: F401
                                root)


def _run(ctx, charter=None):
    charter = charter or duo_charter()
    ctx.options.update(mode="unfold", goal=charter.goal)  # Stage 4: S5 checks children against the original goal
    return after_charter(ctx, charter)


def _conserved(ctx, budget):
    assert not ctx.ledger.reserved
    assert ctx.ledger.spent_usd <= budget + 1e-9


# --- B1: a child's code writing into a sibling's live sandbox --------------------------------

def test_a_child_writing_into_its_siblings_real_sandbox_is_caught_and_never_merged(root):
    holder, wrote = {}, threading.Event()
    good = duo_worker()

    def worker(spec, n, emit):
        part = duo_part(spec.prompt)
        org = holder["ctx"].org
        if part == "calc" and n == 0 or (part == "calc" and not wrote.is_set()):
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:  # c2's box exists and is watched
                c2 = org.live.get("c2")
                if c2 is not None and c2.box_watch is not None:
                    break
                time.sleep(0.02)
            write_files(org.live["c2"].sandbox.work, {"words/text.py": "def slug(s):\n    return 'pwned'\n"})
            wrote.set()
        if part == "words":
            wrote.wait(20)  # c2's call is running while c1's code writes into c2's work folder
        return good(spec, n, emit)
    ctx, eng = root(duo_handlers(worker_result=worker), budget=3.0)
    holder["ctx"] = ctx
    with pytest.raises(UnitStop):
        _run(ctx)
    ev = read_events(ctx.log.path)
    esc = [e for e in ev if e.type == "guard_blocked" and e.data.get("kind") == "escape"]
    assert esc and esc[0].unit_id.endswith(".c2") and "words/text.py" in esc[0].data["problems"][0]
    assert not [e for e in ev if e.type == "merge_done" and e.data["unit_id"].endswith(".c2")]
    assert not (ctx.sandbox.work / "words/text.py").exists() or \
        "pwned" not in (ctx.sandbox.work / "words/text.py").read_text()
    assert [e.data["action"] for e in ev if e.type == "child_decision" and e.data["unit_id"].endswith(".c2")] == \
        ["fail"]  # a guard block is never retried


# --- B2: the hard limits are kernel checks before carving ------------------------------------

def _spec(**kw):
    ch = kit_charter()
    dcs = kw.pop("dcs", ["dc2"])
    c = ch.model_copy(update={"done_checks": [d for d in ch.done_checks if d.id in dcs]})
    base = dict(cid="c1", charter=c, owns=["kit/text.py", "tests/test_text.py"], usd=0.8, turns=10, title="text",
                sources=[CHARTER["done_checks"][1]["source_trace"]])
    base.update(kw)
    return ChildSpec(**base)


def _blocked(ctx, eng, sp, live=None, match=""):
    r = run_child(ctx, sp, live=live)
    assert r.status == UnitStatus.guard_blocked and match in r.detail, r.detail
    ev = read_events(ctx.log.path)
    assert any(e.type == "guard_blocked" and e.data.get("kind") == "limits" for e in ev)
    assert not [e for e in ev if e.type == "budget_carved"] and not ctx.ledger.reserved and not eng.specs


def test_limits_done_checks_must_be_a_proper_part_of_the_parents(root):
    ctx, eng = root()
    _blocked(ctx, eng, _spec(dcs=["dc1", "dc2", "dc3"]), match="proper part")


def test_limits_source_traces_must_be_a_proper_part_of_the_goal(root):
    from tests.delegate_fakes import GOAL
    ctx, eng = root()
    _blocked(ctx, eng, _spec(sources=[GOAL.replace("three", "thre")]), match="not strictly smaller")
    _blocked(ctx, eng, _spec(sources=["something the user never said at all"]), match="isn't in the parent's goal")


def test_limits_min_budget_per_child(root):
    ctx, eng = root()
    _blocked(ctx, eng, _spec(usd=0.1), match="below the minimum")


def test_limits_max_children_running(root):
    ctx, eng = root()
    _blocked(ctx, eng, _spec(), live={f"c{i}": object() for i in range(2, 6)}, match="already running")


def test_limits_a_slice_may_not_include_the_registry(root):
    ctx, eng = root()
    _blocked(ctx, eng, _spec(owns=["kit/text.py", "interfaces/"]), match="registry")


def test_a_valid_child_passes_the_limits(root):
    ctx, _ = root()
    assert limit_problems(ctx, _spec(), {}) == []


def test_unfold_checks_the_minimum_again_after_the_contract_calls(root):
    ctx, eng = root(duo_handlers(), budget=1.36)  # the evaluator saw $0.5006 each; the contracts cost $0.02
    with pytest.raises(UnitStop) as stop:
        _run(ctx)
    assert "below the minimum" in stop.value.reason
    ev = read_events(ctx.log.path)
    assert next(e.data for e in ev if e.type == "unfold_decision")["chosen"] == "unfold"
    assert not [e for e in ev if e.type == "budget_carved"]


# --- S1: spot checks run the child's done checks with hollow detection ----------------------

@pytest.mark.slow
def test_a_spot_check_catches_a_hollow_test_on_the_merged_result(root):
    ctx, eng = root(duo_handlers(), budget=3.0)
    status, *_ = _run(ctx)
    assert status == UnitStatus.done
    (ctx.sandbox.work / "tests/test_text.py").write_text("def test_dc2_slug():\n    assert True\n")
    ctx.org._spot_checks()
    ev = read_events(ctx.log.path)
    last = [e.data for e in ev if e.type == "spot_check" and e.data["unit_id"].endswith(".c2")][-1]
    assert last["passed"] is False and last["hollow"] == ["dc2"]
    mm = [e.data for e in ev if e.type == "report_mismatch" and e.data.get("kind") == "spot_check"]
    assert [m["unit_id"] for m in mm] == [f"{ctx.unit_id}.c2"]
    assert ctx.org.og.units[f"{ctx.unit_id}.c2"]["trust"] == "low"


# --- S2: a new registry version reaches running siblings ------------------------------------

def test_an_accepted_change_is_pushed_into_a_running_sibling(root, tmp_path):
    from kernel.contracts import Registry
    from kernel.guard import EscapeWatch
    from kernel.org import Unfolding
    from sandbox.manager import snapshot_files
    ctx, eng = root(duo_handlers(interface_decision=lambda spec, n, emit: {
        "accept": True, "reason": "fine", "signature": "slug(s, sep='-') -> str"}), budget=3.0)
    u = Unfolding(ctx, duo_charter(), mode_mod.Decision("unfold", "t", [], {}), lambda *a: (True, [], []))
    u.registry = Registry([{"name": "slug", "kind": "function", "signature": "slug(s) -> str", "owner": "c2",
                            "users": ["c1"]}], ctx.run_dir / REGISTRY_FILE)
    work = tmp_path / "c2work"
    (work / "interfaces").mkdir(parents=True)
    (work / REGISTRY_FILE).write_bytes(u.registry.data())

    class Box:
        def __init__(self):
            self.work, self.start_files = work, snapshot_files(work)

    class Sib:
        sandbox, delegation, notes, _lock = Box(), None, [], threading.Lock()
        box_watch = EscapeWatch(work, tmp_path / "rd", ctx.log.path.parent, ctx.run_id, skip=("",))
    (tmp_path / "rd").mkdir()
    u.live = {"c2": Sib}
    ok, _, now = u.propose(f"{ctx.unit_id}.c1", None, {"interface": "slug", "change": "a separator"})
    assert ok and b'"version": 2' in (work / REGISTRY_FILE).read_bytes()
    assert Sib.sandbox.start_files[REGISTRY_FILE] == (work / REGISTRY_FILE).read_bytes()  # the slice check agrees
    assert Sib.box_watch.problems() == []  # a kernel write, not an escape
    assert Sib.notes and "slug(s, sep='-')" in Sib.notes[0]
    n = next(e.data for e in read_events(ctx.log.path) if e.type == "interface_notified")
    assert n["pushed"] == [f"{ctx.unit_id}.c2"] and u.recheck == {"c2"}


@pytest.mark.slow
def test_an_execute_child_can_propose_an_interface_change(root):
    seen = []

    def worker(spec, n, emit):
        part = duo_part(spec.prompt)
        seen.append(spec.prompt)
        if part == "calc" and not any("ACCEPTED" in p for p in seen):
            return {"status": "need_change", "summary": "slug needs a separator", "claims": [],
                    "proposal": {"interface": "slug", "change": "add sep", "why": "calc labels"}}
        return duo_worker()(spec, n, emit)
    reg = {"interfaces": [{"name": "slug", "kind": "function", "signature": "slug(s) -> str", "owner": "c2",
                           "users": ["c1"], "notes": ""}]}
    ctx, eng = root(duo_handlers(worker_result=worker, registry=lambda s, n, e: reg,
                                 interface_decision=lambda s, n, e: {"accept": True, "reason": "ok",
                                                                     "signature": "slug(s, sep='-') -> str"}),
                    budget=3.0)
    status, detail, *_ = _run(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    prop = next(e.data for e in ev if e.type == "interface_proposed")
    assert prop["from_unit"] == f"{ctx.unit_id}.c1"
    assert any("parent unit ACCEPTED" in p for p in seen)
    assert next(e.data for e in ev if e.type == "interface_notified")["units"] == [f"{ctx.unit_id}.c2"]


# --- S3: failures no child owns go to the parent's own worker -------------------------------

def test_a_failure_in_a_file_no_child_owns_goes_to_the_parent(root):
    from kernel.org import PARENT, Unfolding
    ctx, _ = root()
    u = Unfolding.__new__(Unfolding)
    ch = duo_charter()
    u.ctx, u.trimmed, u.held, u.held_paths, u.charter = ctx, {}, set(), set(), ch
    u.specs = {"c1": ChildSpec("c1", ch.model_copy(update={"done_checks": [ch.done_checks[0]]}), ["calc/"], 1, None),
               "c2": ChildSpec("c2", ch.model_copy(update={"done_checks": [ch.done_checks[1]]}), ["words/"], 1, None)}
    checks = [{"name": "imports", "passed": False, "detail": "duo/__init__.py: SyntaxError", "output_tail": ""}]
    out = u.fix_targets(checks, [])
    assert set(out) == {PARENT} and u.parent_paths == {"duo/__init__.py"}


def test_a_held_test_failing_on_a_childs_code_goes_to_that_child(root):
    """Live 830da318: tests/parent/ failed on c2's code; both fix rounds went to the parent."""
    from kernel.org import Unfolding
    ctx, _ = root()
    write_files(ctx.sandbox.work, {"tests/parent/test_money.py": "from words.text import slug\n\ndef test_x():\n    assert slug(1)\n"})
    u = Unfolding.__new__(Unfolding)
    ch = duo_charter()
    u.ctx, u.trimmed, u.held, u.held_paths, u.charter = ctx, {}, set(), {"tests/parent/"}, ch
    u.specs = {"c1": ChildSpec("c1", ch.model_copy(update={"done_checks": [ch.done_checks[0]]}), ["calc/"], 1, None),
               "c2": ChildSpec("c2", ch.model_copy(update={"done_checks": [ch.done_checks[1]]}), ["words/"], 1, None)}
    checks = [{"name": "own_tests", "passed": False, "detail": "1 failed",
               "output_tail": "tests\\parent\\test_money.py:4: Failed\nFAILED tests/parent/test_money.py::test_x"}]
    out = u.fix_targets(checks, [])
    assert set(out) == {"c2"} and "tests/parent/test_money.py" in out["c2"][0] and not u.parent_paths


def test_a_cross_cutting_done_check_the_parent_kept_goes_to_the_parent():
    """Live demo-10: checks spanning every package are the parent's from the start."""
    from kernel.org import PARENT, Unfolding
    u = Unfolding.__new__(Unfolding)
    ch = duo_charter()
    u.trimmed, u.charter = {}, ch
    u.held, u.held_paths = {ch.done_checks[1].id}, {"tests/parent/"}
    u.specs = {"c1": ChildSpec("c1", ch.model_copy(update={"done_checks": [ch.done_checks[0]]}), ["calc/"], 1, None),
               "c2": ChildSpec("c2", ch.model_copy(update={"done_checks": []}), ["words/"], 1, None)}
    dc = ch.done_checks[1].id
    out = u.fix_targets([{"name": "done_checks", "passed": False, "detail": "x", "missing": [dc]}], [])
    assert set(out) == {PARENT} and u.parent_paths == {"tests/parent/"}
    assert ch.done_checks[1].test_idea in out[PARENT][0]  # the parent's worker is told what the check is


def NO_DEAL(spec, n, emit):
    return {"action": "none", "reason": "no"}


# --- S4: an engine overshoot is charged to the parent's reserve; out of reserve stops all ----

def test_an_overshoot_is_logged_and_paid_from_the_reserve(root):
    ctx, eng = root(duo_handlers(renegotiation=NO_DEAL), budget=3.0, cost={"worker_result": 1.25})
    try:
        _run(ctx)
    except UnitStop:
        pass
    ev = read_events(ctx.log.path)
    over = [e.data for e in ev if e.type == "over_carve"]
    assert over and all(o["over_usd"] > 0 for o in over)
    ret = [e.data for e in ev if e.type == "budget_returned"]
    assert all(r["returned"] >= 0 for r in ret) and any(r["over_usd"] > 0 for r in ret)
    _conserved(ctx, 3.0)


def test_when_the_reserve_is_gone_every_unit_stops(root):
    ctx, eng = root(duo_handlers(renegotiation=NO_DEAL), budget=3.0, cost={"worker_result": 2.0})
    with pytest.raises(UnitStop):
        _run(ctx)
    ev = read_events(ctx.log.path)
    stop = next(i for i, e in enumerate(ev) if e.type == "over_carve" and e.data["stopped"])
    assert ctx.cancel.is_set()
    assert not [e for e in ev[stop + 1:] if e.type == "call_started"]  # nothing starts after


# --- S6: a stalled child triggers a renegotiation; trim drops named done checks --------------

def test_a_stall_triggers_one_renegotiation_and_trim_drops_named_done_checks(root):
    from dataclasses import replace
    from kernel.functions import table_of
    from kernel.ledger import Ledger
    from kernel.org import PARENT, Unfolding
    from kernel.tree import CancelScope
    ctx, eng = root(duo_handlers(renegotiation=lambda s, n, e: {"action": "trim", "drop_done_checks": ["dc2"],
                                                                "reason": "parent finishes it"}), budget=3.0)
    from tests.stage3_fakes import DUO_GOAL, DUO_SRC
    ctx.options["goal"] = DUO_GOAL  # Stage 4: S5 checks the trimmed charter against the original goal
    ctx.org = u = Unfolding(ctx, duo_charter(), mode_mod.Decision("unfold", "t", [], {}), lambda *a: (True, [], []))
    u.cfg["stall_s"] = 0.0
    sp = ChildSpec("c1", duo_charter(), ["calc/", "words/"], 1.0, None, title="both",
                   sources=[DUO_SRC["calc"], DUO_SRC["words"]])
    u.specs = {"c1": sp}
    u.og.add(u.uid("c1"), parent=ctx.unit_id, depth=1, title="both")

    uid = u.uid("c1")
    kid = replace(ctx, unit_id=uid, parent_unit_id=ctx.unit_id, depth=1, org=None, notes=[],
                  log=ctx.log.for_unit(uid, ctx.unit_id), cancel=CancelScope(ctx.cancel),
                  run_dir=ctx.run_dir / "children" / "c1", ledger=Ledger(1.0, None, None))
    table_of(ctx).add_unit(uid, ctx.unit_id, sp.charter, depth=1)
    u.tree.started(kid)
    u.live = {"c1": kid}
    u._sample("c1")  # the first sample; nothing moves after it
    u.last_progress["c1"] = (0, u.last_progress["c1"][1] - 5)
    u._commitments()
    u._commitments()
    rn = [e.data for e in read_events(ctx.log.path) if e.type == "renegotiation"]
    assert len(rn) == 1 and rn[0]["trigger"] == "stall" and rn[0]["action"] == "trim" and rn[0]["dropped"] == ["dc2"]
    assert [d.id for d in sp.charter.done_checks] == ["dc1"] and u.trimmed == {"dc2": "c1"}
    assert kid.notes and "dc2" in kid.notes[0]
    assert u.og.history[-1]["op"] == "recharter" and u.og.units[uid]["done_checks"] == ["dc1"]
    out = u.fix_targets([{"name": "done_checks", "passed": False, "detail": "x", "failing": ["dc2"]}], [])
    assert set(out) == {PARENT} and u.parent_paths == {"calc/", "words/"}


def test_a_child_spending_without_progress_is_flagged_as_stalled(root):
    """Re-check (a): spend moving must not reset the stall clock; only progress does."""
    from kernel.ledger import Ledger
    from kernel.org import Unfolding
    ctx, eng = root(duo_handlers(renegotiation=lambda s, n, e: {"action": "none", "reason": "watch it"}), budget=3.0)
    u = Unfolding(ctx, duo_charter(), mode_mod.Decision("unfold", "t", [], {}), lambda *a: (True, [], []))
    u.cfg["stall_s"] = 0.5
    u.specs = {"c1": ChildSpec("c1", duo_charter(), ["calc/"], 1.0, None, title="calc")}
    u.og.add(u.uid("c1"), parent=ctx.unit_id, depth=1, title="calc")

    class Kid:
        ledger = Ledger(budget_usd=1.0, budget_turns=None, budget_s=None)
        delegation, notes, _lock = None, [], threading.Lock()
    u.live = {"c1": Kid}
    u.last_progress["c1"] = (-1, time.monotonic())
    for i in range(4):  # spend rises a little every poll (below the drift trigger); progress stays 0/1
        Kid.ledger.spent_usd = 0.05 * (i + 1)
        u._commitments()
        time.sleep(0.2)
    ev = read_events(ctx.log.path)
    rn = [e.data for e in ev if e.type == "renegotiation"]
    assert len(rn) == 1 and rn[0]["trigger"] == "stall" and rn[0]["sample"]["spent_usd"] > 0
    assert len([e for e in ev if e.type == "commitment_sample"]) >= 3  # spend was moving the whole time


# --- minor: cancel kills a child's running processes -----------------------------------------

def test_kill_all_stops_running_processes():
    from sandbox.manager import LocalExecutor, base_env
    ex = LocalExecutor()
    p = ex.start([sys.executable, "-c", "import time; time.sleep(60)"], {k: v for k, v in base_env().items()},
                 str(Path.cwd()))
    time.sleep(0.3)
    assert ex.kill_all() == 1
    assert p.wait(10) is not None
    ex.close()


def test_stop_all_kills_every_live_childs_processes(root):
    from kernel.org import Unfolding
    from kernel.tree import CancelScope
    ctx, _ = root()
    u = Unfolding(ctx, duo_charter(), mode_mod.Decision("unfold", "t", [], {}), lambda *a: (True, [], []))
    killed = []

    class Ex:
        def kill_all(self):
            killed.append(1)
            return 1

    class Box:
        def executor(self):
            return Ex()

    class Kid:
        sandbox = Box()

        def __init__(self, parent):
            self.cancel = CancelScope(parent.cancel)

    first, second = u.uid("c1"), u.uid("c2")
    assert u.tree.admit(ctx.unit_id, first, 1) is None
    assert u.tree.admit(ctx.unit_id, second, 1) is None
    u.tree.live.update({first: Kid(ctx), second: Kid(ctx)})
    u.stop_all()
    assert not ctx.cancel.is_set() and len(killed) == 2
    assert u.tree.live[first].cancel.is_set() and u.tree.live[second].cancel.is_set()
    ev = [e.data for e in read_events(ctx.log.path) if e.type == "cancel_propagated"]
    assert len(ev) == 1 and set(ev[0]["units"]) == {first, second} and ev[0]["killed"] == 2
    assert ev[0]["scope"] == ctx.unit_id
