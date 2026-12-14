"""Stage 3 offline fakes: a root unit context without a full run (for child/evaluator tests),
and the activity graph of the small `kit` job (tests/delegate_fakes.py) for the fake engine."""

from __future__ import annotations

import uuid

import pytest

from kernel import config
from kernel.charter import Charter
from kernel.guard import Guard
from kernel.ledger import Ledger
from kernel.tasks import goal_task
from kernel.unit_runner import Ctx
from log.events import EventLog
from sandbox.manager import LocalSandbox
from tests.delegate_fakes import CHARTER, GOAL, FakeEngine, default_handlers


def kit_charter() -> Charter:
    return Charter.model_validate({**CHARTER, "goal": GOAL, "budget": {},
                                   "done_checks": [{**d, "id": f"dc{i + 1}"} for i, d in enumerate(CHARTER["done_checks"])]})


def act(aid, name, dcs, touches, deps=(), skills=("python",), services=(), uncertainty="med", source=None):
    return {"id": aid, "name": name, "outputs": list(touches), "done_checks": list(dcs), "depends_on": list(deps),
            "skills": list(skills), "touches": list(touches), "services": list(services), "uncertainty": uncertainty,
            "source_trace": source or "Build a Python package `kit` with three parts"}


def kit_activities() -> dict:
    return {"activities": [
        act("A1", "money", ["dc1"], ["kit/money.py", "tests/test_money.py"],
            source="`kit/money.py` has to_money(value) that returns a Decimal with two places"),
        act("A2", "text", ["dc2"], ["kit/text.py", "tests/test_text.py"],
            source="`kit/text.py` has slug(s) that lowercases and joins words with dashes"),
        act("A3", "report", ["dc3"], ["kit/__init__.py", "kit/report.py", "tests/test_report.py"], deps=["A1"],
            source="`kit/report.py` has report(amounts) that returns the total as text using to_money"),
    ]}


@pytest.fixture
def root(tmp_path, monkeypatch):
    """make(handlers, budget, cost, depth) -> (ctx, engine): a root unit ready to call engines."""
    monkeypatch.setattr(config, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    made = []

    def make(handlers=None, budget=2.0, cost=None, depth=0):
        run_id = str(uuid.uuid4())
        run_dir = config.RUNS / run_id
        run_dir.mkdir(parents=True)
        log = EventLog(config.LOGS / f"{run_id}.events.jsonl", run_id, "claude")
        log.unit_id = f"u-{run_id[:8]}"
        box = LocalSandbox(run_id)
        box.create()
        box.setup(tmp_path / "no-starter")
        eng = FakeEngine(config.LOGS, handlers or default_handlers(), cost)
        watched = tmp_path / "watched"
        watched.mkdir(exist_ok=True)
        ctx = Ctx(task=goal_task(GOAL, run_dir / "task"), run_id=run_id, unit_id=log.unit_id, log=log, sandbox=box,
                  ledger=Ledger(budget_usd=budget, budget_turns=80, budget_s=2700.0), guard=Guard([watched]),
                  run_dir=run_dir, options={"goal": GOAL, "mode": "auto", "check": False}, depth=depth)
        ctx.engines["claude"] = eng
        log.ours("unit_started", "root", unit_id=log.unit_id, parent_unit_id=None, goal=GOAL, budget={})
        made.append(box)
        return ctx, eng
    yield make
    for box in made:
        box.delete()
