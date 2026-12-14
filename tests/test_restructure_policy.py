"""Stage 5 restructuring limits and decision rights, exercised with pure operation plans."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from kernel import alarms, config, decide, diagnosis, health, loadmeter, oscillation, restructure as rs
from kernel.functions import table_of
from kernel.orggraph import OrgGraph
from kernel.tree import tree_of
from log.events import read_events
from tests.stage3_fakes import kit_charter, root  # noqa: F401  (fixture)


def _org(ctx):
    tree = tree_of(ctx)
    og = tree.og = OrgGraph(ctx.unit_id)
    table = table_of(ctx)
    for cid in ("one", "two"):
        uid = f"{ctx.unit_id}.{cid}"
        og.add(uid, parent=ctx.unit_id, depth=1, title=cid, owns=[f"{cid}/"], budget={"carved_usd": 1.0})
        table.add_unit(uid, ctx.unit_id, depth=1)
    return og


def _split(ctx, og, cid="one", usd=0.0):
    return rs.split(og.to_json(), f"{ctx.unit_id}.{cid}",
                    [{"cid": "a", "owns": [f"{cid}/"], "budget_usd": usd}, {"cid": "b", "owns": []}])


def test_an_immediate_merge_reversing_a_split_is_refused(root):
    ctx, _ = root()
    og = _org(ctx)
    split = _split(ctx, og)
    checks = []
    oscillation.register(checks)
    decide.register(checks)
    assert all(check(ctx, split)[0] for check in checks)
    rs.apply_to_graph(og, split, approved_by=split.unit)
    oscillation.record(ctx, split, time.time())
    ctx.log.ours("restructure_applied", plan=split.as_dict())

    merge = rs.merge(og.to_json(), f"{split.unit}.a")
    assert checks[0](ctx, merge)[:2] == (False, "split_merge_cooldown")
    assert checks[0](ctx, _split(ctx, og, cid="two"))[0]
    ctx.tree = None  # a human pause rebuilds the tree from the same log
    assert checks[0](ctx, merge)[:2] == (False, "split_merge_cooldown")


def test_run_restructuring_budget_counts_changes_and_management_spend(root, monkeypatch):
    settings = config.load_engines()
    limits = {"cooldown_s": 5, "max_changes": 1, "max_usd": 0.5}
    monkeypatch.setattr(config, "load_engines", lambda: {**settings, "restructure": limits})
    ctx, _ = root()
    og = _org(ctx)
    first = _split(ctx, og)
    second = _split(ctx, og, cid="two")
    assert oscillation.check(ctx, first)[0]
    oscillation.record(ctx, first, time.time() - 10)
    assert oscillation.check(ctx, second)[:2] == (False, "restructure_budget")

    # The USD limit also applies to a run that has not changed its structure yet.
    ctx, _ = root()
    og = _org(ctx)
    for call_id, purpose, cost in (("d", "diagnosis", 0.4), ("r", "restructure", 0.1), ("w", "work", 1.0)):
        call = ctx.log.for_call(call_id)
        call.ours("call_started", purpose=purpose)
        call.ours("call_finished", cost_usd=cost, tokens={"input_tokens": 12})
    events = read_events(ctx.log.path)
    expected = {"calls": 2, "tokens": 24, "cost_usd": 0.5}
    load = loadmeter.compute(events)
    assert load["restructuring"] == loadmeter.org_load(events, ctx.unit_id)["restructuring"] == expected
    assert load["manager"]["cost_usd"] == expected["cost_usd"]
    assert oscillation.check(ctx, _split(ctx, og))[:2] == (False, "restructure_budget")


def test_diagnosis_spends_the_run_restructuring_budget(root, monkeypatch):
    settings = config.load_engines()
    max_usd = 0.08
    limits = {**settings["restructure"], "max_usd": max_usd}
    monkeypatch.setattr(config, "load_engines", lambda: {**settings, "restructure": limits})
    ctx, engine = root(cost={"health_diagnosis": max_usd})
    for _ in range(settings["health"]["audit_failures"]):
        ctx.log.ours("audit_verdict", passed=False)
    signals = health.check(ctx)
    assert diagnosis.diagnose(ctx, signals)["applied"]
    assert loadmeter.restructuring(read_events(ctx.log.path)) == {"calls": 1, "tokens": 1050, "cost_usd": max_usd}
    assert ctx.calls[-1].role == ctx.calls[-1].purpose == "diagnosis"
    assert engine.specs[-1].max_budget_usd == max_usd
    assert diagnosis.diagnose(ctx, signals) == {}
    assert engine.counts["health_diagnosis"] == 1


def test_an_in_rights_change_skips_the_parent(root):
    ctx, _ = root()
    og = _org(ctx)
    split = _split(ctx, og, usd=0.3)
    assert decide.decide(ctx, split)["by"] == split.unit

    ctx.org = SimpleNamespace(merge_lock=threading.RLock())
    tree_of(ctx).admit(ctx.unit_id, split.unit, 1)
    with ctx.org.merge_lock:
        result = decide.decide(ctx, split)
    assert (result["decision"], result["rule"]) == ("refuse", "checkpoint")


def test_an_out_of_rights_change_goes_to_the_nearest_owner(root):
    ctx, _ = root()
    og = _org(ctx)
    split = _split(ctx, og)
    table = table_of(ctx)
    table.rows[split.unit]["rights"]["creating_children"] = "propose"
    result = decide.decide(ctx, split)
    assert (result["decision"], result["by"], result["rule"]) == ("apply", ctx.unit_id, "creating_children")
    logged = read_events(ctx.log.path)[-1]
    assert logged.type == "restructure_checked" and logged.data["rule"] == result["rule"]

    widen = rs.adjust_rights(table.rows, split.unit, "quality_bar", "decide")
    assert decide.decide(ctx, widen)["by"] == ctx.unit_id


def test_a_goal_changing_recharter_goes_to_the_human(root):
    ctx, _ = root()
    og = _org(ctx)
    charter = kit_charter().model_dump()
    keep_goal = rs.recharter(og.to_json(), ctx.unit_id, charter)
    assert decide.decide(ctx, keep_goal)["decision"] == "apply"

    loosen = rs.recharter(og.to_json(), ctx.unit_id, {**charter, "constraints": []})
    assert decide.decide(ctx, loosen)["rule"] == "preserve_charter"

    plan = rs.recharter(og.to_json(), ctx.unit_id, {"goal": "Replace the Python package with a web app"})
    result = decide.decide(ctx, plan)
    assert (result["decision"], result["by"], result["rule"]) == ("human", "human", "goal_change")
    assert plan.charter["goal"] in alarms.pending(ctx)[-1]["question"]
