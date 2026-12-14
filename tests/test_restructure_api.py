"""Stage 5, step 1: the org-graph version chain, checkpoints, and pure operation plans."""

from __future__ import annotations

import json
import threading
import time

import pytest

from kernel import checkpoint, restructure as rs
from kernel.functions import table_of
from kernel.orggraph import OrgGraph
from kernel.unit_runner import WORKER_SCHEMA
from log.events import read_events
from tests.delegate_fakes import default_handlers, write_files
from tests.stage3_fakes import root  # noqa: F401  (fixture)


def graph(tmp_path, events=None):
    og = OrgGraph("r", tmp_path / "orggraph.json",
                  on_change=lambda v, data, meta=None: events is not None and events.append((v, meta)))
    og.update("r", budget={"carved_usd": 3.0})
    og.add("r.c1", parent="r", depth=1, title="calc", owns=["calc/", "tests/c1/"], activities=["A1", "A2"],
           done_checks=["dc1", "dc2"], budget={"carved_usd": 1.0, "spent_usd": 0.2})
    og.add("r.c2", parent="r", depth=1, title="words", owns=["words/"], activities=["A3"], done_checks=["dc3"],
           budget={"carved_usd": 1.0, "spent_usd": 0.1})
    return og


def carved(og):
    return round(sum(u["budget"]["carved_usd"] or 0 for u in og.units.values() if u["parent"]), 6)


def test_the_version_chain_is_consistent_and_each_version_carries_its_diff(tmp_path):
    events = []
    og = graph(tmp_path, events)
    before = carved(og)
    groups = [{"cid": "a", "owns": ["calc/"], "activities": ["A1"], "done_checks": ["dc1"], "budget_usd": 0.4},
              {"cid": "b", "owns": ["tests/c1/"], "activities": ["A2"], "done_checks": ["dc2"], "budget_usd": 0.4}]
    v1 = rs.apply_to_graph(og, rs.split(og.to_json(), "r.c1", groups, "overloaded"), approved_by="r")
    assert v1["diff"]["added"] == ["r.c1.a", "r.c1.b"] and carved(og) == pytest.approx(before)  # budget conserved
    v2 = rs.apply_to_graph(og, rs.merge(og.to_json(), "r.c2", reason="idle"), approved_by="r")
    assert v2["diff"]["removed"] == ["r.c2"] and "words/" in og.units["r"]["owns"]
    assert og.units["r"]["budget"]["carved_usd"] == pytest.approx(3.0 + 0.9)  # c2's unspent $0.9 went to the parent
    v3 = og.restore(og.history[1]["version"], "worse")
    assert v3["op"] == "rollback" and set(og.units) == {"r", "r.c1", "r.c1.a", "r.c1.b", "r.c2"}  # c2 is back
    hist = og.history
    assert [h["op"] for h in hist] == ["create", "split", "merge", "rollback"]
    assert all(h["parent_version"] == prev["version"] and h["version"] > prev["version"]
               for prev, h in zip(hist, hist[1:]))
    structural = [(v, m) for v, m in events if m]
    assert [m["op"] for _, m in structural] == ["split", "merge", "rollback"]
    assert all(m["approved_by"] and m["reason"] and "diff" in m for _, m in structural)
    saved = json.loads((tmp_path / "orggraph.json").read_text(encoding="utf-8"))
    assert [h["version"] for h in saved["history"]] == [h["version"] for h in hist]
    again = OrgGraph("r", saved=saved)  # a resumed run keeps the chain
    assert again.structural_version == og.structural_version


def test_operation_plans_are_pure(tmp_path, root):
    og = graph(tmp_path)
    ctx, _ = root()
    table = table_of(ctx)
    table.add_unit("r.c1", ctx.unit_id, depth=1)
    data, file_bytes, version, rows = og.to_json(), (tmp_path / "orggraph.json").read_bytes(), og.version, table.as_rows()
    groups = [{"cid": "a", "owns": ["calc/"], "budget_usd": 0.3}, {"cid": "b", "owns": ["tests/c1/"], "budget_usd": 0.3}]
    plans = [rs.split(data, "r.c1", groups), rs.merge(data, "r.c1", "r.c2"), rs.merge(data, "r.c2"),
             rs.recharter(data, "r.c2", {"goal": "words only"}), rs.reassign(data, "A3", "activity", "r.c2", "r.c1",
                                                                              owns=["words/"]),
             rs.adjust_rights(table.rows, "r.c1", "quality_bar", "never")]
    assert [p.op for p in plans] == ["split", "merge", "merge", "recharter", "reassign", "adjust_rights"]
    assert og.to_json() == data and og.version == version and (tmp_path / "orggraph.json").read_bytes() == file_bytes
    assert table.as_rows() == rows
    assert plans[1].budget_moved() == pytest.approx(0.8) and plans[1].remove == ["r.c1"]
    with pytest.raises(rs.PlanError):
        rs.split(data, "r.c1", [{"cid": "a", "owns": ["words/"]}, {"cid": "b", "owns": []}])  # not its files
    with pytest.raises(rs.PlanError):
        rs.split(data, "r.c1", [{"cid": "a", "owns": [], "budget_usd": 0.5}, {"cid": "b", "owns": [], "budget_usd": 0.5}])


@pytest.mark.parametrize(("frm", "to"), [("r.c1", "r.c1.a"), ("r.c1.a", "r.c2.a")])
def test_reassign_rejects_different_levels_and_subtrees(tmp_path, frm, to):
    og = graph(tmp_path)
    og.add("r.c1.a", parent="r.c1", depth=2, title="calc", owns=["calc/"])
    og.add("r.c2.a", parent="r.c2", depth=2, title="words", owns=["words/"])
    with pytest.raises(rs.PlanError, match="aren't siblings"):
        rs.reassign(og.to_json(), "T1", "task", frm, to, owns=["calc/"])


def test_reassign_rejects_a_path_already_covered_by_another_sibling(tmp_path):
    og = graph(tmp_path)
    og.update("r.c1", owns=["calc/ops.py"])
    og.add("r.c3", parent="r", depth=1, title="other calc", owns=["calc/"])
    with pytest.raises(rs.PlanError, match="already assigned to r.c3"):
        rs.reassign(og.to_json(), "A1", "activity", "r.c1", "r.c2", owns=["calc/ops.py"])


def test_a_pause_waits_for_a_safe_point_and_a_resume_loses_nothing(root):
    started, release = threading.Event(), threading.Event()
    calls = []

    def worker(spec, n, emit):
        calls.append(n)
        if n == 0:
            started.set()
            release.wait(10)
        return {"status": "done", "summary": "ok", "claims": []}
    ctx, _ = root(default_handlers(worker_result=worker))
    write_files(ctx.sandbox.work, {"calc/ops.py": "x = 1\n", "tests/test_ops.py": "def test_x():\n    pass\n"})
    run = lambda: ctx.call("work", "worker", "go", schema=WORKER_SCHEMA, workdir=ctx.sandbox.work)  # noqa: E731
    first = threading.Thread(target=run)
    first.start()
    assert started.wait(10)
    got = {}
    pauser = threading.Thread(target=lambda: got.update(cp=checkpoint.pause(ctx, "split", timeout_s=10)))
    pauser.start()
    time.sleep(0.3)
    assert pauser.is_alive()  # it waits for the running call (a safe point), it doesn't kill it
    release.set()
    pauser.join(10)
    first.join(10)
    cp = got["cp"]
    assert cp is not None and set(cp["workspace"]) == {"calc/ops.py", "tests/test_ops.py"}
    spent = ctx.ledger.spent_usd
    second = threading.Thread(target=run)
    second.start()
    time.sleep(0.4)
    assert calls == [0] and second.is_alive()  # no new call starts while paused
    assert checkpoint.resume(ctx, cp, "split done") == []
    second.join(10)
    assert calls == [0, 1] and ctx.ledger.spent_usd > spent and not ctx.ledger.reserved
    ev = [e for e in read_events(ctx.log.path) if e.type in ("unit_paused", "unit_resumed")]
    assert [e.type for e in ev] == ["unit_paused", "unit_resumed"] and ev[0].data["safe"] and ev[1].data["lost"] == []
