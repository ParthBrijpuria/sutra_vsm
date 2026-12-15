"""One mode, part A2: the 62fd9a8d fixes for budgets (fake engine only).

- a share that can't be reserved is `budget_short`; `over_budget` is only real overspend;
- a fix round is sized from what is left (one audit's reserve, a floor per fix task); if not all
  fix tasks reach the floor, the ones with the most problems run and the rest are `fix_skipped`.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from kernel import config, unit_runner
from kernel.delegate import (AUDIT_RESERVE_TURNS, AUDIT_RESERVE_USD, MIN_TASK_TURNS, MIN_TASK_USD, Delegation,
                             budget_stop, short_detail, split_fixes)
from kernel.ledger import Ledger
from kernel.unit import UnitStatus
from log import store
from log.events import read_events
from log.units import fold_unit
from viewer.show import render

from tests.delegate_fakes import GOAL, FakeEngine, default_handlers


def of(events, type_):
    return [e for e in events if e.type == type_]


# --- budget_short vs over_budget ----------------------------------------------------------

def test_a_share_that_cannot_be_reserved_is_budget_short_and_real_overspend_is_over_budget():
    led = Ledger(budget_usd=2.0, budget_turns=80, budget_s=None, spent_usd=1.05, spent_turns=60)
    stop = budget_stop(led, "not enough budget left for a task's share (turns: 20 left, needs 24)")
    assert stop.status == UnitStatus.budget_short and "turns: 20 left, needs 24" in stop.reason
    spent = Ledger(budget_usd=2.0, budget_turns=80, budget_s=None, spent_usd=2.04, spent_turns=60)
    stop = budget_stop(spent, "x")
    assert stop.status == UnitStatus.over_budget and stop.reason.startswith("money spent: $2.0400 of $2.00")
    out_of_turns = Ledger(budget_usd=2.0, budget_turns=80, budget_s=None, spent_usd=1.0, spent_turns=80)
    assert budget_stop(out_of_turns, "x").status == UnitStatus.over_budget


def test_the_share_names_the_resource_that_is_short():
    led = Ledger(budget_usd=2.0, budget_turns=80, budget_s=None, spent_usd=1.05, spent_turns=60)
    status = {"T1": "done", "T3": "pending", "T5": "pending"}
    d = Delegation.__new__(Delegation)
    d.ctx = SimpleNamespace(ledger=led, task=SimpleNamespace(limits=SimpleNamespace(max_turns=40)))
    d.tg = SimpleNamespace(order=lambda: list(status), status=status)
    d.promised = {}
    assert d._share("T3") is None  # 20 turns // 3 = 6 < 8: the old rule, outside a fix round
    assert d.short == {"resource": "turns", "left": 20, "needs": 24}
    assert short_detail(d.short) == "not enough budget left for a task's share (turns: 20 left, needs 24)"
    assert short_detail({"resource": "usd", "left": 0.0612, "needs": 0.2}) == \
        "not enough budget left for a task's share (usd: $0.06 left, needs $0.20)"
    d.fixing, d.fix_shares = True, {"T3": (0.4239, 8), "T5": (0.4239, 8)}
    assert d._share("T3") == (0.4239, 8) and d.short is None  # a fix round: the share split_fixes sized


def test_budget_short_is_a_status_of_its_own_and_is_not_retried(monkeypatch):
    assert UnitStatus("budget_short") is UnitStatus.budget_short != UnitStatus.over_budget
    calls = []

    def fake(task_id=None, **kw):
        calls.append(kw)
        return unit_runner.Outcome("r", UnitStatus.budget_short, None, "not enough budget left")
    monkeypatch.setattr(unit_runner, "run_unit", fake)
    assert [o.status for o in unit_runner.run_unit_with_retries(goal="x")] == [UnitStatus.budget_short]
    assert len(calls) == 1


# --- sizing a fix round -------------------------------------------------------------------

def test_split_fixes_keeps_one_audit_and_splits_the_rest_62fd9a8d():
    """62fd9a8d: 20 of 80 turns and $0.95 left, fix tasks for T3 and T5. The old rule gave each
    20 // (2 + 1) = 6 turns < 8 and stopped; one audit's reserve instead of a whole share fits both."""
    shares, skipped, short = split_fixes({"T3": ["a", "b"], "T5": ["c", "d", "e"]}, 0.9478, 20,
                                         floor_usd=MIN_TASK_USD, floor_turns=MIN_TASK_TURNS, order=["T3", "T5"])
    assert skipped == [] and short is None
    assert list(shares) == ["T5", "T3"]  # most problems first
    assert all(t == (20 - AUDIT_RESERVE_TURNS) // 2 >= MIN_TASK_TURNS for _u, t in shares.values())
    assert sum(u for u, _t in shares.values()) <= 0.9478 - AUDIT_RESERVE_USD + 1e-9


def test_split_fixes_runs_the_most_problems_first_and_skips_the_rest():
    problems = {"T1": ["x"], "T2": ["x", "y", "z"], "T3": ["x", "y"], "T4": ["x"]}
    shares, skipped, short = split_fixes(problems, 5.0, 23, floor_usd=MIN_TASK_USD, floor_turns=MIN_TASK_TURNS,
                                         order=["T1", "T2", "T3", "T4"])
    assert list(shares) == ["T2", "T3"] and shares["T2"] == (round((5.0 - AUDIT_RESERVE_USD) / 2, 4), 9)
    assert skipped == ["T1", "T4"]  # ties keep the plan order
    assert short == {"resource": "turns", "left": 23, "needs": AUDIT_RESERVE_TURNS + 4 * MIN_TASK_TURNS}
    # money can be the short one too, and a turn cap applies
    shares, skipped, short = split_fixes({"A": ["x"], "B": ["x"]}, 0.17, None, floor_usd=MIN_TASK_USD,
                                         floor_turns=MIN_TASK_TURNS)
    assert list(shares) == ["A"] and skipped == ["B"] and short["resource"] == "usd"
    shares, _s, _ = split_fixes({"A": ["x"]}, None, 300, floor_usd=0.05, floor_turns=8, cap_turns=40)
    assert shares == {"A": (None, 40)}


def test_split_fixes_with_no_room_for_even_one_skips_them_all():
    shares, skipped, short = split_fixes({"T3": ["a"], "T5": ["b"]}, 1.0, 10, floor_usd=MIN_TASK_USD,
                                         floor_turns=MIN_TASK_TURNS, order=["T3", "T5"])
    assert shares == {} and skipped == ["T3", "T5"]
    assert short == {"resource": "turns", "left": 10, "needs": AUDIT_RESERVE_TURNS + 2 * MIN_TASK_TURNS}


# --- a 62fd9a8d-shaped delegate run (fake engine) -----------------------------------------

class ShapedEngine(FakeEngine):
    """FakeEngine whose first review call lands the ledger at `turns`/`usd` spent, like 62fd9a8d
    (60 of 80 turns, $1.05 of $2 when its integration round started)."""

    def __init__(self, *a, turns: int = 60, usd: float = 1.05, **kw):
        super().__init__(*a, **kw)
        self.at_turns, self.at_usd = turns, usd
        self.turns_sum, self.usd_sum = 0, 0.0
        self.sum_lock = threading.Lock()

    def run(self, spec, executor, on_event=None):
        title = spec.json_schema["title"]
        n = self.counts.get(title, 0)
        res = super().run(spec, executor, on_event)
        with self.sum_lock:
            if title == "review" and n == 0:
                res.turns = self.at_turns - self.turns_sum
                res.cost_usd = round(self.at_usd - self.usd_sum, 6)
            self.turns_sum += res.turns or 0
            self.usd_sum += res.cost_usd or 0.0
        return res


def review_hitting(*evidence: str):
    def review(spec, n, emit):
        if n:
            return {"findings": [], "summary": "fine"}
        return {"findings": [{"what": f"test of {e} only checks that strings exist", "evidence": e,
                              "severity": "high", "done_check": ""} for e in evidence], "summary": "gaps"}
    return review


@pytest.fixture
def shaped(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "DB", tmp_path / "index.sqlite")
    watched = tmp_path / "watched"
    watched.mkdir()
    monkeypatch.setattr(config, "guard_roots", lambda: [watched])
    monkeypatch.setattr(unit_runner.versions, "path_commit", lambda p: {"commit": None, "dirty": True})
    monkeypatch.setattr(unit_runner.versions, "project_commit", lambda: {"commit": None, "dirty": True})

    def go(review, turns=60, usd=1.05):
        eng = ShapedEngine(config.LOGS, default_handlers(review=review), turns=turns, usd=usd)
        monkeypatch.setattr(unit_runner, "make_engine", lambda name: eng)
        out = unit_runner.run_unit(goal=GOAL, mode="delegate")
        return out, read_events(config.LOGS / f"{out.run_id}.events.jsonl"), eng
    return go


@pytest.mark.slow  # a full delegate run with an integration round
def test_a_62fd9a8d_shaped_run_runs_its_fix_round(shaped):
    out, events, eng = shaped(review_hitting("kit/text.py line 2", "kit/report.py line 4"))
    assert out.status == UnitStatus.done, out.detail
    ir = of(events, "integration_round")[0].data
    assert ir["left"] == {"usd": pytest.approx(0.95, abs=1e-6), "turns": 20}
    assert [(f["task_id"], f["share_turns"]) for f in ir["fix_tasks"]] == [("T2", 8), ("T3", 8)]
    assert ir["skipped"] == [] and not of(events, "fix_skipped") and not of(events, "task_waiting")
    fix = [e for e in of(events, "task_started") if e.data["kind"] == "fix"]
    assert sorted(e.task_id for e in fix) == ["T2", "T3"] and {e.data["reserve_turns"] for e in fix} == {8}
    assert [v["passed"] for v in fold_unit(events)["verdicts"]] == [False, True]


@pytest.mark.slow
def test_a_fix_round_too_small_for_all_runs_the_most_problems_and_logs_the_skipped(shaped):
    # 80 - 57 = 23 turns: one audit (4) + two fix tasks of 9; T3 has two findings, T1 and T2 one each
    out, events, _ = shaped(review_hitting("kit/report.py line 4", "kit/report.py line 5", "kit/money.py line 2",
                                           "kit/text.py line 2"), turns=57)
    assert out.status == UnitStatus.done, out.detail
    ir = of(events, "integration_round")[0].data
    assert [f["task_id"] for f in ir["fix_tasks"]] == ["T3", "T1"]
    assert [s["task_id"] for s in ir["skipped"]] == ["T2"]
    skipped = of(events, "fix_skipped")
    assert [e.data["task_id"] for e in skipped] == ["T2"] and skipped[0].task_id == "T2"
    assert skipped[0].data["resource"] == "turns" and skipped[0].data["left"] == 23
    assert skipped[0].data["needs"] == AUDIT_RESERVE_TURNS + 3 * MIN_TASK_TURNS
    assert skipped[0].data["reason"].startswith("not enough budget left for a task's share (turns: 23 left")
    assert "kit/text.py" in skipped[0].data["problems"][0]
    assert sorted(e.task_id for e in of(events, "task_started") if e.data["kind"] == "fix") == ["T1", "T3"]


@pytest.mark.slow
def test_no_room_for_any_fix_task_ends_budget_short_and_the_store_and_report_show_it(shaped):
    out, events, _ = shaped(review_hitting("kit/text.py line 2"), turns=70)  # 10 left: 4 + 8 > 10 - nothing fits
    assert out.status == UnitStatus.budget_short
    assert out.detail == "not enough budget left for a fix task's share (turns: 10 left, needs 12)"
    assert [e.data["task_id"] for e in of(events, "fix_skipped")] == ["T2"]
    assert of(events, "alarm_raised")[-1].data["type"] == "budget_exhausted"
    unit = fold_unit(events)
    assert unit["report"]["status"] == "budget_short" and unit["status"] == "budget_short"
    con = store.connect(config.DB)
    rows = store.list_runs(con, status="budget_short")
    assert [r["run_id"] for r in rows] == [out.run_id] and not store.list_runs(con, status="over_budget")
    assert any("budget_short" in line for line in render(events))


# --- the same sizing for an unfolding parent's fix children ----------------------------------

def test_unfold_fix_children_split_money_and_turns_with_a_floor(tmp_path):
    from kernel.charter import Charter
    from kernel.child import ChildSpec
    from kernel.org import Unfolding
    from log.events import EventLog
    ch = Charter.model_validate({"goal": "g", "transformation": "t", "customer": "c", "budget": {},
                                 "done_checks": [{"id": "dc1", "test_idea": "x", "source_trace": "g"}],
                                 "constraints": [], "out_of_scope": [], "open_questions": [],
                                 "decision_rights": {"may_decide": [], "must_ask": []}})
    log = EventLog(tmp_path / "r.events.jsonl", "r", "claude")
    led = Ledger(budget_usd=4.0, budget_turns=80, budget_s=None, spent_usd=2.4, spent_turns=50)  # $1.60, 30 turns
    u = Unfolding.__new__(Unfolding)
    u.ctx = SimpleNamespace(ledger=led, log=log, unit_id="u-r")
    u.cfg = {"min_child_usd": 0.5, "parent_reserve": 0.25}
    u.specs = {c: ChildSpec(c, ch.model_copy(deep=True), [f"{c}/"], 1.0, 40, share_usd=1.0) for c in ("c1", "c2", "c3")}
    targets = {"c1": ["a"], "c2": ["a", "b"], "c3": ["a"]}
    fixes = u._size_fixes(targets, 1)
    # $1.50 and 26 turns after one audit's reserve: three children would get $0.50 / 8 turns (< 12),
    # two get $0.75 / 13 turns: c2 (two problems) and c1 (plan order); c3 is skipped
    assert [(sp.cid, sp.usd, sp.turns) for sp in fixes] == [("c2", 0.75, 13), ("c1", 0.75, 13)]
    assert all(sp.charter.budget.turns == 13 and sp.attempt == 2 for sp in fixes)
    assert sum(sp.turns for sp in fixes) + AUDIT_RESERVE_TURNS <= 30  # the old split gave each 75% of the turns
    ev = [e for e in read_events(log.path) if e.type == "fix_skipped"]
    assert [(e.data["unit_id"], e.data["resource"], e.data["left"], e.data["needs"]) for e in ev] == \
        [("u-r.c3", "turns", 30, AUDIT_RESERVE_TURNS + 3 * (MIN_TASK_TURNS + AUDIT_RESERVE_TURNS))]


def test_a_bigger_money_budget_buys_turns_at_the_same_rate_and_time_stays_under_30_minutes():
    """43ca9b27: $18 kept the 80-turn cap of a $2 run and stopped budget_short with $16.75 left."""
    from kernel.tasks import TaskLimits
    lim = TaskLimits()  # max_turns 40, timeout_s 900, max_budget_usd 2.0
    assert unit_runner.run_caps(lim, 2.0) == (80, 1800.0)  # 3 x 900 s is capped at 30 minutes
    lim.max_budget_usd = 18.0
    assert unit_runner.run_caps(lim, 2.0) == (720, 1800.0)
    lim.max_budget_usd = 1.5  # a smaller budget keeps the task's own turn cap
    assert unit_runner.run_caps(lim, 2.0)[0] == 80
    lim.unit_timeout_s = 600  # a shorter explicit limit stays
    assert unit_runner.run_caps(lim, 2.0, None)[1] == 600.0
