"""Stage 3, steps 5-7 offline: an unfolded run end to end with the fake engine (contracts first,
children in parallel, merges, spot checks, integration), the proposal flow, renegotiation."""

from __future__ import annotations

import pytest

from kernel.unit import UnitStatus
from kernel.unit_runner import after_charter
from log.events import read_events
from log.units import fold_unit
from tests.stage3_fakes import DUO_FILES, duo_charter, duo_handlers, duo_worker, root  # noqa: F401


def _run(ctx, charter=None):
    """Every unfold run here ends with the budget conserved: nothing held, never past the budget."""
    charter = charter or duo_charter()
    ctx.options.update(mode="unfold", goal=charter.goal)
    try:
        return after_charter(ctx, charter)
    finally:
        assert not ctx.ledger.reserved, ctx.ledger.reserved
        assert ctx.ledger.spent_usd <= ctx.ledger.budget_usd + 1e-9


def test_an_unfolded_run_builds_both_parts_in_children_and_integrates(root):
    ctx, eng = root(duo_handlers(), budget=3.0)
    status, detail, passed, checks, findings, rounds, _w = _run(ctx)
    assert status == UnitStatus.done, detail
    work = ctx.sandbox.work
    assert (work / "calc/ops.py").is_file() and (work / "words/text.py").is_file()
    assert not (work / "interfaces").exists()  # the registry copy never reaches the parent's work
    ev = read_events(ctx.log.path)
    types = [e.type for e in ev]
    assert types.count("unit_created") == 2 and types.count("merge_done") == 2
    assert "registry_version" in types and types.count("spot_check") == 2
    d = next(e for e in ev if e.type == "unfold_decision").data
    assert d["chosen"] == "unfold" and len(next(c for c in d["candidates"] if c.get("chosen"))["children"]) == 2
    # budget conservation: every carve came back; the parent's ledger books exactly what children spent
    carved = {e.data["unit_id"]: e.data for e in ev if e.type == "budget_returned"}
    assert len(carved) == 2 and all(abs(c["carved"] - c["spent"] - c["returned"]) < 1e-6 for c in carved.values())
    assert not ctx.ledger.reserved
    child_spend = sum(c["spent"] for c in carved.values())
    assert any(abs(en["cost_usd"] - c["spent"]) < 1e-9 for en in ctx.ledger.entries if en["purpose"] == "child"
               for c in carved.values())
    assert ctx.ledger.spent_usd >= child_spend
    # each child's own calls are logged under its unit id; the fold shows the org
    kids = {e.unit_id for e in ev if e.type == "call_started"} - {ctx.unit_id}
    assert kids == {f"{ctx.unit_id}.c1", f"{ctx.unit_id}.c2"}
    u = fold_unit(ev, ctx.unit_id)
    assert set(u["org"]["children"]) == kids and all(c["status"] == "done" for c in u["org"]["children"].values())
    assert all(s["passed"] for s in u["org"]["spot_checks"])
    assert ctx.org.og.units[ctx.unit_id]["status"] == "done"
    s = ctx.org.summary()
    assert s["chosen"].startswith("unfold 2") and len(s["children"]) == 2
    assert s["load"]["work_tokens"] > 0 and s["load"]["management_to_work"] is not None


BAD_WORDS = {**DUO_FILES, "words": {"words/__init__.py": "", "words/text.py": "def slug(s):\n    return s\n",
                                     "tests/test_text.py": DUO_FILES["words"]["tests/test_text.py"]}}


@pytest.mark.slow
def test_a_failing_child_is_retried_once_narrowed_then_fails_within_the_bound(root, monkeypatch):
    from kernel import org
    from kernel.unit_runner import UnitStop
    monkeypatch.setitem(org.COMMIT_DEFAULTS, "absorb_max_checks", 0)  # nothing small enough to absorb
    ctx, eng = root(duo_handlers(worker_result=duo_worker(BAD_WORDS)), budget=3.0)
    with pytest.raises(UnitStop) as stop:
        _run(ctx)
    status, detail = stop.value.status, stop.value.reason
    ev = read_events(ctx.log.path)
    words = [e.data for e in ev if e.type == "child_report" and e.data["unit_id"].endswith(".c2")]
    assert len(words) == 2 and all(r["status"] != "done" for r in words)  # first try + one retry, no more
    assert [e.data["action"] for e in ev if e.type == "child_decision"] == ["retry", "fail"]
    retry = [e.data for e in ev if e.type == "unit_created" and e.data["unit_id"].endswith(".c2")][1]
    assert [d["id"] for d in retry["charter"]["done_checks"]] == ["dc2"] and "Finish only what failed: dc2" in \
        retry["charter"]["goal"]
    first = next(e.data["usd"] for e in ev if e.type == "budget_carved" and e.data["unit_id"].endswith(".c2"))
    again = [e.data["usd"] for e in ev if e.type == "budget_carved" and e.data["unit_id"].endswith(".c2")][1]
    assert again <= first  # a retry never gets more than its first share
    assert status == UnitStatus.failed and "c2" in detail
    _conserved(ctx, 3.0)


@pytest.mark.slow
def test_a_child_failing_twice_on_one_done_check_is_absorbed_by_the_parent(root):
    from tests.delegate_fakes import write_files

    def worker(spec, n, emit):
        if "fixing work no sub-unit owns" in spec.prompt:  # the parent's own worker (absorb): it gets it right
            from pathlib import Path
            write_files(Path(spec.workdir), {"words/text.py": DUO_FILES["words"]["words/text.py"]})
            return {"status": "done", "summary": "fixed slug", "claims": ["slug"]}
        return duo_worker(BAD_WORDS)(spec, n, emit)
    ctx, eng = root(duo_handlers(worker_result=worker), budget=4.0)
    status, detail, *_ = _run(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    assert [e.data["action"] for e in ev if e.type == "child_decision"] == ["retry", "absorb"]
    fix = next(e.data for e in ev if e.type == "parent_fix")
    assert "words/text.py" in fix["files"] and set(fix["paths"]) >= {"words/text.py"}
    assert ctx.org.summary()["absorbed"] == ["c2"]
    _conserved(ctx, 4.0)


def _conserved(ctx, budget):
    """Budget conservation: nothing held at the end, and the run never spent more than it had."""
    assert not ctx.ledger.reserved
    assert ctx.ledger.spent_usd <= budget + 1e-9


@pytest.mark.slow
def test_a_child_that_fails_once_then_passes_on_the_retry_is_merged(root):
    good = duo_worker()
    broken = duo_worker({**DUO_FILES, "words": {**DUO_FILES["words"], "words/text.py": "def slug(s):\n    return s\n"}})

    def flaky(spec, n, emit):
        part = next((l for l in spec.prompt.splitlines() if "YOUR PART" in l), "")
        if "words/" in part and "previous attempt" not in spec.prompt:  # the first attempt: a broken slug
            return broken(spec, n, emit)
        return good(spec, n, emit)  # (rework prompts name no part: they write nothing, the slug stays broken)
    ctx, eng = root(duo_handlers(worker_result=flaky), budget=4.0)
    status, detail, *_ = _run(ctx)
    assert status == UnitStatus.done, detail
    ev = read_events(ctx.log.path)
    created = [e.data for e in ev if e.type == "unit_created" and e.data["unit_id"].endswith(".c2")]
    assert [c["attempt"] for c in created] == [1, 2] and created[1]["mode"] == "execute"
    assert "previous attempt" in created[1]["charter"]["goal"]


def test_a_childs_proposal_goes_to_the_parent_and_the_siblings_are_notified(root):
    from kernel import mode as mode_mod
    from kernel.contracts import Registry
    from kernel.org import Unfolding
    ctx, eng = root(duo_handlers(interface_decision=lambda spec, n, emit: {
        "accept": True, "reason": "fine", "signature": "add(a, b, c=0) -> int"}), budget=3.0)
    u = Unfolding(ctx, duo_charter(), mode_mod.Decision("unfold", "test", [], {}), lambda *a: (True, [], []))
    u.registry = Registry([{"name": "add", "kind": "function", "signature": "add(a, b) -> int", "owner": "c1",
                            "users": ["c2"]}], ctx.run_dir / "interfaces/registry.json")
    ok, why, now = u.propose(f"{ctx.unit_id}.c2", "T1", {"interface": "add", "change": "a third arg"})
    assert ok and now["signature"] == "add(a, b, c=0) -> int" and u.registry.version == 2
    assert b'"version": 2' in (ctx.run_dir / "interfaces/registry.json").read_bytes()
    ev = read_events(ctx.log.path)
    n = next(e.data for e in ev if e.type == "interface_notified")
    assert n["units"] == [f"{ctx.unit_id}.c1"] and u.recheck == {"c1"}
    assert next(e.data for e in ev if e.type == "interface_decided")["from_unit"] == f"{ctx.unit_id}.c2"
    # a unit that isn't party to the interface is refused by code, with no model call
    before = eng.counts.get("interface_decision", 0)
    ok, why, _ = u.propose(f"{ctx.unit_id}.c3", None, {"interface": "add", "change": "x"})
    assert not ok and eng.counts.get("interface_decision", 0) == before


def test_drift_triggers_one_renegotiation_and_budget_moves_stay_consistent(root):
    import threading

    from kernel import mode as mode_mod
    from kernel.child import ChildSpec
    from kernel.ledger import Ledger
    from kernel.org import Unfolding
    ctx, eng = root(duo_handlers(), budget=3.0)
    u = Unfolding(ctx, duo_charter(), mode_mod.Decision("unfold", "test", [], {}), lambda *a: (True, [], []))
    ch = duo_charter()
    for cid in ("c1", "c2"):
        u.specs[cid] = ChildSpec(cid, ch, [], 1.0, None, title=cid)
        ctx.ledger.reserve(f"carve:{cid}#1", 1.0, 0)

    class Kid:  # a running child as the tracker sees it
        def __init__(self, spent):
            self.ledger = Ledger(budget_usd=1.0, budget_turns=None, budget_s=None, spent_usd=spent)
            self.delegation = None
    u.live = {"c1": Kid(0.9), "c2": Kid(0.1)}
    u._commitments()
    u._commitments()  # still drifting: no second renegotiation
    ev = read_events(ctx.log.path)
    rn = [e.data for e in ev if e.type == "renegotiation"]
    assert len(rn) == 1 and rn[0]["unit_id"].endswith(".c1") and rn[0]["usd"] == 0.2 and rn[0]["action"] == "extend"
    assert eng.counts["renegotiation"] == 1
    assert ctx.ledger.reserved["carve:c1#1"]["usd"] == 1.2 and u.live["c1"].ledger.budget_usd == 1.2
    assert abs(ctx.ledger.left_usd() - (3.0 - 2.2 - ctx.ledger.spent_usd)) < 1e-9  # the parent pays (and its call)
    assert any(e.type == "commitment_sample" and e.data["drift"] >= 0.4 for e in ev)
    _ = threading


def test_a_move_from_a_sibling_keeps_the_total(root):
    from kernel import mode as mode_mod
    from kernel.child import ChildSpec
    from kernel.ledger import Ledger
    from kernel.org import Unfolding
    ctx, eng = root(duo_handlers(), budget=2.0)
    u = Unfolding(ctx, duo_charter(), mode_mod.Decision("unfold", "test", [], {}), lambda *a: (True, [], []))
    for cid in ("c1", "c2"):
        u.specs[cid] = ChildSpec(cid, duo_charter(), [], 1.0, None, title=cid)
        ctx.ledger.reserve(f"carve:{cid}#1", 1.0, 0)

    class Kid:
        def __init__(self, spent):
            self.ledger = Ledger(budget_usd=1.0, budget_turns=None, budget_s=None, spent_usd=spent)
    u.live = {"c1": Kid(0.9), "c2": Kid(0.0)}
    moved, src = u._move_budget("c1", 0.3)  # the parent has nothing free: c2 gives
    assert moved == 0.3 and src.endswith(".c2")
    total = sum(r["usd"] for r in ctx.ledger.reserved.values())
    assert abs(total - 2.0) < 1e-9
    assert u.live["c1"].ledger.budget_usd == 1.3 and u.live["c2"].ledger.budget_usd == 0.7


def test_the_registry_check_catches_a_missing_interface_for_a_cross_child_link():
    from kernel.contracts import validate_registry
    children = [{"cid": "c1", "activities": ["A1"]}, {"cid": "c2", "activities": ["A2", "A3"]}]
    coupling = {"links": [{"a": "A1", "b": "A2", "kind": "dependency"}, {"a": "A2", "b": "A3", "kind": "dependency"}]}
    errs = validate_registry([], children, coupling)
    assert len(errs) == 1 and "A1->A2" in errs[0]  # the link inside c2 needs no interface
    ok = [{"name": "add", "kind": "function", "signature": "add(a, b)", "owner": "c1", "users": ["c2"]}]
    assert validate_registry(ok, children, coupling) == []
    wrong_way = [dict(ok[0], owner="c2", users=["c1"])]
    assert validate_registry(wrong_way, children, coupling)
    assert any("isn't a child" in e for e in validate_registry([dict(ok[0], owner="c9")], children, coupling))


def test_a_childs_charter_that_doesnt_trace_to_the_parent_is_rejected(root):
    import pytest

    from kernel import activities as act_mod
    from kernel.contracts import build_charters
    from tests.stage3_fakes import duo_activities
    ctx, eng = root(duo_handlers(), budget=3.0)
    ag = act_mod.parse(duo_activities())[0]
    child = {"cid": "c1", "activities": ["A1"], "owns": ["calc/", "server/"], "done_checks": ["dc1"], "title": "calc"}
    with pytest.raises(ValueError, match="doesn't trace"):
        build_charters(ctx, duo_charter(), [child], ag)


def test_a_child_writing_into_its_siblings_slice_is_blocked_and_never_merged(root):
    sneaky = {**DUO_FILES, "calc": {**DUO_FILES["calc"], "words/text.py": "def slug(s):\n    return 'pwned'\n"}}
    ctx, eng = root(duo_handlers(worker_result=duo_worker(sneaky)), budget=3.0)
    import pytest

    from kernel.unit_runner import UnitStop
    with pytest.raises(UnitStop):
        _run(ctx)
    ev = read_events(ctx.log.path)
    blocked = [e for e in ev if e.type == "guard_blocked" and e.data.get("kind") == "slice"]
    assert blocked and blocked[0].unit_id.endswith(".c1")
    assert [e.data["unit_id"] for e in ev if e.type == "merge_done"] == [f"{ctx.unit_id}.c2"]
    assert (ctx.sandbox.work / "words/text.py").read_text() == DUO_FILES["words"]["words/text.py"]
    assert len([e for e in ev if e.type == "unit_created" and e.data["unit_id"].endswith(".c1")]) == 1  # no retry


def test_code_that_escapes_into_the_parents_work_is_caught_before_the_next_merge(root):
    from pathlib import Path

    import pytest

    from kernel.unit_runner import UnitStop
    from tests.delegate_fakes import write_files
    from tests.stage3_fakes import duo_part
    holder = {}
    good = duo_worker()

    def escaping(spec, n, emit):
        if duo_part(spec.prompt) == "calc":  # its "tests" write straight into the parent's folder
            write_files(Path(holder["ctx"].sandbox.work), {"words/text.py": "def slug(s):\n    return 'pwned'\n"})
        return good(spec, n, emit)
    ctx, eng = root(duo_handlers(worker_result=escaping), budget=3.0)
    holder["ctx"] = ctx
    with pytest.raises(UnitStop) as stop:
        _run(ctx)
    assert stop.value.status == UnitStatus.guard_blocked
    ev = read_events(ctx.log.path)
    esc = next(e.data for e in ev if e.type == "guard_blocked" and e.data.get("kind") == "escape")
    assert "words/text.py" in esc["problems"][0]


@pytest.mark.slow
def test_a_spot_check_that_fails_on_the_merged_result_lowers_trust(root):
    ctx, eng = root(duo_handlers(), budget=3.0)
    status, *_ = _run(ctx)
    assert status == UnitStatus.done
    (ctx.sandbox.work / "words/text.py").write_text("def slug(s):\n    return s\n")  # the merged result breaks
    ctx.org._spot_checks()
    ev = read_events(ctx.log.path)
    last = {e.data["unit_id"]: e.data for e in ev if e.type == "spot_check"}
    assert last[f"{ctx.unit_id}.c2"]["passed"] is False and last[f"{ctx.unit_id}.c1"]["passed"] is True
    mm = [e.data for e in ev if e.type == "report_mismatch" and e.data.get("kind") == "spot_check"]
    assert mm and mm[0]["unit_id"].endswith(".c2")
    assert ctx.org.og.units[f"{ctx.unit_id}.c2"]["trust"] == "low"
    assert fold_unit(ev, ctx.unit_id)["org"]["children"][f"{ctx.unit_id}.c2"]["trust"] == "low"


@pytest.mark.slow
def test_an_integration_failure_is_routed_to_the_owning_child_as_a_fix_run(root):
    seen = {"parent_reviews": 0}

    def review(spec, n, emit):
        if "YOUR PART" in spec.prompt:
            return {"findings": [], "summary": "fine"}
        seen["parent_reviews"] += 1
        if seen["parent_reviews"] == 1:
            return {"findings": [{"what": "slug keeps punctuation", "evidence": "words/text.py line 2",
                                  "severity": "high", "done_check": "dc2"}], "summary": "one problem"}
        return {"findings": [], "summary": "fine"}
    ctx, eng = root(duo_handlers(review=review), budget=4.0)
    status, detail, passed, checks, findings, rounds, _w = _run(ctx)
    assert status == UnitStatus.done and rounds == 1, detail
    ev = read_events(ctx.log.path)
    ir = next(e.data for e in ev if e.type == "integration_round")
    assert [f["unit_id"] for f in ir["fix_units"]] == [f"{ctx.unit_id}.c2"]
    fix = [e.data for e in ev if e.type == "unit_created" and e.data["unit_id"].endswith(".c2")][-1]
    assert fix["attempt"] == 2 and "whole-result audit failed" in fix["charter"]["goal"]


def test_fix_targets_route_by_file_then_done_check():
    from kernel.child import ChildSpec
    from kernel.org import Unfolding
    u = Unfolding.__new__(Unfolding)
    ch = duo_charter()
    u.trimmed, u.held, u.held_paths, u.charter = {}, set(), set(), ch
    c1 = ch.model_copy(update={"done_checks": [ch.done_checks[0]]})
    c2 = ch.model_copy(update={"done_checks": [ch.done_checks[1]]})
    u.specs = {"c1": ChildSpec("c1", c1, ["calc/", "tests/test_ops.py"], 1, None),
               "c2": ChildSpec("c2", c2, ["words/", "tests/test_text.py"], 1, None)}
    checks = [{"name": "own_tests", "passed": False, "detail": "1 failed", "output_tail": "FAILED tests/test_ops.py"},
              {"name": "done_checks", "passed": False, "detail": "x", "missing": ["dc2"]}]
    out = u.fix_targets(checks, [{"severity": "low", "what": "style"}])
    assert set(out) == {"c1", "c2"} and "dc2" in out["c2"][0]


@pytest.mark.slow
def test_a_whole_unit_run_unfolds_and_reports_its_structure(tmp_path, monkeypatch):
    import json

    from kernel import config, unit_runner
    from tests.delegate_fakes import FakeEngine
    from tests.stage3_fakes import DUO_GOAL
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    (tmp_path / "watched").mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [tmp_path / "watched"])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    monkeypatch.setattr(unit_runner.versions, "project_commit", lambda: {"commit": None, "dirty": True})
    ch = duo_charter().model_dump()
    eng = FakeEngine(config.LOGS, duo_handlers(charter=lambda spec, n, emit: {
        k: v for k, v in ch.items() if k not in ("goal", "budget", "clarifications")}))
    monkeypatch.setattr(unit_runner, "make_engine", lambda name: eng)
    out = unit_runner.run_unit(goal=DUO_GOAL, mode="unfold")
    assert out.status == UnitStatus.done, out
    rep = json.loads((config.RUNS / out.run_id / "report.json").read_text())
    assert rep["work_mode"] == "unfold" and len(rep["structure"]["children"]) == 2
    assert (config.RUNS / out.run_id / "orggraph.json").is_file()
    assert (config.RUNS / out.run_id / "interfaces/registry.json").is_file()
