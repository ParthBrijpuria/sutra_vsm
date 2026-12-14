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
from tests.delegate_fakes import CHARTER, GOAL, FakeEngine, act, default_handlers, kit_activities  # noqa: F401


def kit_charter() -> Charter:
    return Charter.model_validate({**CHARTER, "goal": GOAL, "budget": {},
                                   "done_checks": [{**d, "id": f"dc{i + 1}"} for i, d in enumerate(CHARTER["done_checks"])]})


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
        (run_dir / "charter.json").write_text(kit_charter().model_dump_json(), encoding="utf-8")  # the limits read it
        made.append(box)
        return ctx, eng
    yield make
    for box in made:
        box.delete()


# ---------------------------------------------------------------------------
# `duo`: two packages in two areas, no links between them -> the evaluator can unfold it
# ---------------------------------------------------------------------------

DUO_GOAL = ("Build two small Python packages. `calc/ops.py` has add(a, b) that returns the sum of two numbers. "
            "`words/text.py` has slug(s) that lowercases and joins words with dashes.")
DUO_SRC = {"calc": "`calc/ops.py` has add(a, b) that returns the sum of two numbers",
           "words": "`words/text.py` has slug(s) that lowercases and joins words with dashes"}
DUO_FILES = {
    "calc": {"calc/__init__.py": "", "calc/ops.py": "def add(a, b):\n    return a + b\n",
             "tests/test_ops.py": "from calc.ops import add\n\n\ndef test_dc1_add():\n    assert add(2, 3) == 5\n"},
    "words": {"words/__init__.py": "", "words/text.py": "def slug(s):\n    return '-'.join(s.lower().split())\n",
              "tests/test_text.py": "from words.text import slug\n\n\ndef test_dc2_slug():\n"
                                    "    assert slug('Hello Big World') == 'hello-big-world'\n"},
}


def duo_charter() -> Charter:
    return Charter.model_validate({
        "goal": DUO_GOAL, "transformation": "two packages calc and words", "customer": "the user", "budget": {},
        "done_checks": [{"id": "dc1", "test_idea": "add returns the sum", "source_trace": DUO_SRC["calc"]},
                        {"id": "dc2", "test_idea": "slug joins words with dashes", "source_trace": DUO_SRC["words"]}],
        "constraints": [], "out_of_scope": [], "decision_rights": {"may_decide": [], "must_ask": []},
        "open_questions": []})


def duo_activities() -> dict:
    return {"activities": [
        act("A1", "calc", ["dc1"], list(DUO_FILES["calc"]), source=DUO_SRC["calc"]),
        act("A2", "words", ["dc2"], list(DUO_FILES["words"]), source=DUO_SRC["words"]),
    ]}


def duo_part(prompt: str) -> str | None:
    """Which part a child's worker prompt is about (its 'YOUR PART' line)."""
    for line in prompt.splitlines():
        if "YOUR PART" in line:
            return "calc" if "calc/" in line else "words" if "words/" in line else None
    return None


def duo_worker(files=None, part_of=duo_part):
    """An honest execute worker for a duo child; files[part] overrides what it writes."""
    from pathlib import Path

    from tests.delegate_fakes import write_files
    files = files or DUO_FILES

    def handler(spec, n, emit):
        part = part_of(spec.prompt)
        write_files(Path(spec.workdir), files[part] if part else {})
        return {"status": "done", "summary": f"{part} done", "claims": ["did it"]}
    return handler


def duo_handlers(**over) -> dict:
    h = default_handlers(
        activities=lambda spec, n, emit: duo_activities(),
        driver_labels=lambda spec, n, emit: {"labels": [
            {"id": a, "technology": "python", "customer": "developer", "time": "one-off", "decision_load": "med"}
            for a in ("A1", "A2")]},
        child_wording=lambda spec, n, emit: {"children": [
            {"cid": "c1", "transformation": "calc/ops.py with add", "customer": "the user"},
            {"cid": "c2", "transformation": "words/text.py with slug", "customer": "the user"}]},
        registry=lambda spec, n, emit: {"interfaces": []},
        renegotiation=lambda spec, n, emit: {"action": "extend", "usd": 0.2, "reason": "needs more"},
        worker_result=duo_worker(),
    )
    h.update(over)
    return h
