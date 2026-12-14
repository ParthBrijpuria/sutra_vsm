"""Offline tests for Stage 5 health signals and their S4 response."""

import json
from datetime import datetime, timezone

import pytest

from kernel import config, diagnosis, health
from kernel.orggraph import OrgGraph
from kernel.tree import tree_of
from kernel.unit import UnitStatus
from kernel.unit_runner import WORKER_SCHEMA, after_charter
from log import events
from tests.stage3_fakes import default_handlers, duo_charter, duo_handlers, root  # noqa: F401


@pytest.fixture
def clock(monkeypatch):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(health, "_now", lambda: now)
    monkeypatch.setattr(events, "now_iso", lambda: datetime.fromtimestamp(now, timezone.utc).isoformat())

    def advance(seconds):
        nonlocal now
        now += seconds

    return advance


def settings():
    return config.load_engines()["health"]


def drift(log, unit_id):
    log.ours("commitment_sample", "80% spent, 1/4 done", unit_id=unit_id,
             spend=0.8, done=1, total=4, progress=0.25)


def failed_audits(log):
    for round_ in range(2):
        log.ours("check_result", "test timed out", passed=False, round=round_, name="own_tests")
        log.ours("check_result", "missing result", passed=False, round=round_, name="done_checks")
        log.ours("audit_verdict", "FAIL", passed=False, round=round_)


@pytest.mark.parametrize(("signal", "value"), [
    ("escalation_rising", 2),
    ("budget_ahead_of_progress", 0.55),
    ("repeated_audit_failures", 2),
    ("heavy_messaging", 6),
    ("few_decisions", 0),
    ("report_mismatch", 2),
])
def test_health_signal(root, clock, signal, value):
    ctx, _ = root()
    log = ctx.log
    window = settings()["window_s"]
    if signal == "escalation_rising":
        log.ours("alarm_raised", "baseline blocked work", type="blocked")
        clock(window + 1)
        log.ours("alarm_raised", "blocked", type="blocked")
        for _ in range(2):
            log.ours("task_finished", "worker needs help", status="need_help")
    elif signal == "budget_ahead_of_progress":
        drift(log, ctx.unit_id)
    elif signal == "repeated_audit_failures":
        failed_audits(log)
    elif signal == "heavy_messaging":
        sibling = f"{ctx.unit_id}.a"
        for _ in range(3):
            log.ours("interface_proposed", "proposal", from_unit=sibling)
            log.ours("interface_notified", "pushed registry note", from_unit=ctx.unit_id, pushed=[sibling])
    elif signal == "few_decisions":  # a middle manager: the root has no parent to fold into
        subject = f"{ctx.unit_id}.mid"
        assert tree_of(ctx).admit(ctx.unit_id, subject, 1) is None
        log = log.for_unit(subject, ctx.unit_id)
        log.ours("unit_started", "mid starts")
        log.ours("plan_accepted", "3 tasks", taskgraph={"graph": {"nodes": [{"id": f"T{i}"} for i in range(3)]}})
        log.ours("load_sample", "3 decisions so far", decisions=3)
        clock(window + 1)
        log.ours("task_started", "work continues")
        assert health.check(ctx) == []
        clock(window)
        log.ours("task_started", "more work continues")
        log.ours("load_sample", "still 3 decisions", decisions=3)
    else:
        for _ in range(2):
            log.ours("report_mismatch", "claimed done, failed check", claimed="done", actual="failed")
        log.ours("report_mismatch", "claimed failure, passed check", claimed="failed", actual="done")
    fixture_seqs = {e.seq for e in events.read_events(log.path)}
    [hit] = health.check(ctx)
    subject = f"{ctx.unit_id}.mid" if signal == "few_decisions" else ctx.unit_id
    assert (hit["unit_id"], hit["signal"], hit["value"]) == (subject, signal, value)
    assert hit["evidence"] and set(hit["evidence"]) <= fixture_seqs
    assert hit["window"]["seconds"] == (2 * window if signal == "few_decisions" else window)
    assert health.check(ctx) == []
    clock(settings()["cadence_s"])
    assert health.check(ctx) == []
    [logged] = [e for e in events.read_events(log.path) if e.type == "health_signal"]
    assert logged.data == hit


def test_health_cadence_and_delegated_task_progress(root, clock):
    ctx, _ = root()
    log = ctx.log
    log.ours("unit_started", "delegate", budget={"budget_usd": 2})
    log.ours("plan_accepted", "2 tasks", taskgraph={"graph": {"nodes": [{"id": "T1"}, {"id": "T2"}]}})
    assert health.check(ctx) == []
    log.ours("task_status", "first task is running", _task_id="T1", status="running")
    log.ours("call_finished", "spent 80 percent", purpose="task", cost_usd=1.6)
    assert health.check(ctx) == []
    clock(settings()["cadence_s"])
    [hit] = health.check(ctx)
    assert hit["signal"] == "budget_ahead_of_progress"
    assert hit["value"] == 0.8


def test_a_quiet_root_with_working_children_is_not_flagged(root, clock):
    """Audit B2 follow-up: a top-level manager whose children work for minutes is the healthy case."""
    ctx, _ = root()
    tree = tree_of(ctx)
    ctx.log.ours("unfold_decision", "unfold into 2")
    for cid in ("c1", "c2"):
        assert tree.admit(ctx.unit_id, f"{ctx.unit_id}.{cid}", 1) is None
    clock(2 * settings()["window_s"] + 1)
    for cid in ("c1", "c2"):
        ctx.log.for_unit(f"{ctx.unit_id}.{cid}", ctx.unit_id).ours("worker_result", "done", status="done")
    assert not any(hit["signal"] == "few_decisions" for hit in health.check(ctx))


@pytest.mark.parametrize("windows", [1, 2])
def test_execute_leaf_with_a_long_work_call_stays_quiet(root, clock, windows):
    ctx, _ = root()
    tree = tree_of(ctx)
    leaf = f"{ctx.unit_id}.calc"
    assert tree.admit(ctx.unit_id, leaf, 1) is None
    log = ctx.log.for_unit(leaf, ctx.unit_id)
    log.ours("unit_started", "calc starts")
    log.ours("work_mode_chosen", "execute")
    clock(windows * settings()["window_s"] + 1)
    log.ours("worker_result", "claims done", status="done")
    assert not any(hit["signal"] == "few_decisions" and hit["unit_id"] == leaf for hit in health.check(ctx))


def test_normal_unfold_run_is_quiet(root, clock):
    handlers = duo_handlers()
    worker = handlers["worker_result"]
    slow_unit = None
    sampled_mid_audit = False

    def call_unit(call_id):
        records = events.read_events(ctx.log.path)
        return next(e.unit_id for e in records if e.type == "call_started" and e.call_id == call_id)

    def slow_work(spec, n, emit):
        nonlocal slow_unit
        if n == 0:
            slow_unit = call_unit(spec.call_id)
            clock(settings()["window_s"] + 1)
        return worker(spec, n, emit)

    def review(spec, n, emit):
        nonlocal sampled_mid_audit
        active = call_unit(spec.call_id)
        if active == slow_unit:
            records = events.read_events(ctx.log.path)
            assert active != ctx.unit_id
            assert any(e.type == "worker_result" and e.unit_id == active for e in records)
            assert not any(e.type == "unit_finished" and e.unit_id == active for e in records)
            clock(settings()["cadence_s"])
            assert health.check(ctx) == []
            sampled_mid_audit = True
        return {"findings": [], "summary": "fine"}

    ctx, engine = root(duo_handlers(worker_result=slow_work, review=review), budget=3)
    charter = duo_charter()
    ctx.options.update(mode="unfold", goal=charter.goal)
    status, detail, *_ = after_charter(ctx, charter)
    assert status == UnitStatus.done, detail
    assert sampled_mid_audit
    clock(settings()["cadence_s"])
    assert health.check(ctx) == []
    assert not any(e.type == "health_signal" for e in events.read_events(ctx.log.path))
    assert engine.counts.get("health_diagnosis", 0) == 0


def test_flaky_test_uses_local_fix_on_next_work_call(root, clock):
    note = "Replace the wall-clock wait with a deterministic fixture and keep the assertion."

    def diagnose(spec, n, emit):
        data = json.loads(spec.prompt)
        assert data["charter"]["goal"]
        assert data["report"]["checks"]
        assert any(e["type"] == "audit_verdict" for e in data["events"])
        assert data["persistent_signals"] == []
        return {"kind": "non_structural", "reason": "The same test timed out on both attempts.",
                "fix": {"kind": "fix_test", "note": note}}

    def work(spec, n, emit):
        assert note in spec.prompt
        return {"status": "done", "summary": "Replaced the flaky wait"}

    ctx, engine = root(default_handlers(health_diagnosis=diagnose, worker_result=work))
    failed_audits(ctx.log)
    diagnosis.poll(ctx)
    ctx.call("work", "worker", "Retry", schema=WORKER_SCHEMA, workdir=ctx.sandbox.work)
    log = events.read_events(ctx.log.path)
    [local] = [e for e in log if e.type == "diagnosis"]
    assert local.data["applied"] and local.data["fix"]["kind"] == "fix_test"
    assert engine.counts["health_diagnosis"] == 1
    assert not any(e.type == "restructure_proposed" for e in log)


def test_persistent_overload_proposes_split_after_local_work(root, clock):
    def diagnose(spec, n, emit):
        data = json.loads(spec.prompt)
        if n == 0:
            assert not data["persistent_signals"]
            return {"kind": "non_structural", "reason": "Try narrowing the work in the prompt.",
                    "fix": {"kind": "re_prompt", "note": "Finish the smallest component first."}}
        assert [s["signal"] for s in data["persistent_signals"]] == ["budget_ahead_of_progress"]
        return {"kind": "structural", "reason": "The overload continued after narrowing.",
                "operation": {"op": "split", "args": {"groups": [
                    {"cid": "a", "owns": ["a.py"], "budget_usd": 0.1},
                    {"cid": "b", "owns": ["b.py"], "budget_usd": 0.1},
                ]}}}

    ctx, engine = root(default_handlers(health_diagnosis=diagnose))
    tree = tree_of(ctx)
    tree.og = OrgGraph(ctx.unit_id)
    tree.og.update(ctx.unit_id, owns=["a.py", "b.py"])
    snapshot = tree.og.to_json()
    drift(ctx.log, ctx.unit_id)
    first = diagnosis.diagnose(ctx, health.check(ctx))
    assert first["applied"]
    assert not any(e.type == "restructure_proposed" for e in events.read_events(ctx.log.path))
    clock(settings()["window_s"] + 1)
    ctx.call("work", "worker", "Try the local fix", schema=WORKER_SCHEMA, workdir=ctx.sandbox.work)
    drift(ctx.log, ctx.unit_id)
    second = diagnosis.diagnose(ctx, health.check(ctx))
    assert second["plan"]["op"] == "split"
    assert [u["owns"] for u in second["plan"]["add"]] == [["a.py"], ["b.py"]]
    assert tree.og.to_json() == snapshot
    [proposal] = [e for e in events.read_events(ctx.log.path) if e.type == "restructure_proposed"]
    assert proposal.data["plan"] == second["plan"]
    assert engine.counts["health_diagnosis"] == 2


def test_diagnosis_bound_is_per_unit_and_survives_tree_restart(root, clock):
    ctx, engine = root()
    limit = settings()["max_diagnoses_per_unit"]
    for _ in range(limit):
        drift(ctx.log, ctx.unit_id)
        assert diagnosis.diagnose(ctx, health.check(ctx))["applied"]
        clock(settings()["window_s"] + 1)
    ctx.tree = None
    drift(ctx.log, ctx.unit_id)
    assert diagnosis.diagnose(ctx, health.check(ctx)) == {}
    assert engine.counts["health_diagnosis"] == limit
