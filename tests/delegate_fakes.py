"""Stage 2 offline fakes: a scripted engine that answers every kind of call by its --json-schema
title (charter, plan, task_result, interface_decision, worker_result, review), and a small
three-task job (package `kit`) used by the delegate tests."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable

from adapters.base import AgentEvent, RunResult, Status

GOAL = ("Build a Python package `kit` with three parts. `kit/money.py` has to_money(value) that returns a "
        "Decimal with two places. `kit/text.py` has slug(s) that lowercases and joins words with dashes. "
        "`kit/report.py` has report(amounts) that returns the total as text using to_money.")

CHARTER = {
    "transformation": "a package kit with kit/money.py, kit/text.py and kit/report.py",
    "customer": "the user",
    "done_checks": [
        {"test_idea": "to_money returns a two-place Decimal",
         "source_trace": "to_money(value) that returns a Decimal with two places"},
        {"test_idea": "slug lowercases and joins words with dashes",
         "source_trace": "slug(s) that lowercases and joins words with dashes"},
        {"test_idea": "report returns the total as text",
         "source_trace": "report(amounts) that returns the total as text using to_money"},
    ],
    "constraints": [{"text": "a package with three parts", "source_trace": "Build a Python package `kit` with three parts"}],
    "out_of_scope": [],
    "decision_rights": {"may_decide": ["internal design"], "must_ask": []},
    "open_questions": [],
}

# Honest implementations of each task's files (what a good worker writes).
FILES = {
    "T1": {"kit/money.py": "from decimal import Decimal\n\n\ndef to_money(value):\n"
                           "    return Decimal(str(value)).quantize(Decimal('0.01'))\n",
           "tests/test_money.py": "from decimal import Decimal\nfrom kit.money import to_money\n\n\n"
                                  "def test_dc1_two_places():\n    assert to_money(3) == Decimal('3.00')\n"},
    "T2": {"kit/text.py": "def slug(s):\n    return '-'.join(s.lower().split())\n",
           "tests/test_text.py": "from kit.text import slug\n\n\ndef test_dc2_slug():\n"
                                 "    assert slug('Hello Big World') == 'hello-big-world'\n"},
    "T3": {"kit/__init__.py": "",
           "kit/report.py": "from kit.money import to_money\n\n\ndef report(amounts):\n"
                            "    return f'total {to_money(sum(amounts))}'\n",
           "tests/test_report.py": "from kit.report import report\n\n\ndef test_dc3_total():\n"
                                   "    assert report([1, 2]) == 'total 3.00'\n"},
}


def task(tid, title, owns, test_file, dcs, deps=(), provides=(), uses=(), reads=()):
    return {"id": tid, "title": title, "goal": f"make {title}", "depends_on": list(deps), "owns": owns,
            "reads": list(reads), "interfaces": {"provides": list(provides), "uses": list(uses)},
            "done_checks": dcs, "check": {"test_file": test_file, "what": f"{title} works"}, "size": "small"}


def good_plan() -> dict:
    return {
        "tasks": [
            task("T1", "money", ["kit/money.py", "tests/test_money.py"], "tests/test_money.py", ["dc1"],
                 provides=["to_money"]),
            task("T2", "text", ["kit/text.py", "tests/test_text.py"], "tests/test_text.py", ["dc2"],
                 provides=["slug"]),
            task("T3", "report", ["kit/__init__.py", "kit/report.py", "tests/test_report.py"], "tests/test_report.py",
                 ["dc3"], deps=["T1"], uses=["to_money"], reads=["kit/money.py"]),
        ],
        "interfaces": [
            {"name": "to_money", "kind": "function", "signature": "to_money(value) -> Decimal", "owner": "T1",
             "notes": "two places"},
            {"name": "slug", "kind": "function", "signature": "slug(s) -> str", "owner": "T2", "notes": ""},
        ],
        "layout": "kit/ holds three modules; tests/ one file per task",
    }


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


def kit_labels(spec, n, emit) -> dict:
    return {"labels": [{"id": a["id"], "technology": "python", "customer": "developer", "time": "one-off",
                        "decision_load": "med"} for a in kit_activities()["activities"]]}


def write_files(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def task_of(prompt: str) -> str | None:
    """The task id a task worker's prompt is about ("YOUR TASK: T2 ...")."""
    for line in prompt.splitlines():
        if line.startswith("YOUR TASK: "):
            return line.split()[2]
    return None


class FakeEngine:
    """handlers[title](spec, n, emit) -> structured output (dict) or (structured, Status).
    `n` counts calls with that title. Costs per title; events recorded; thread-safe."""
    name = "claude"

    def __init__(self, log_dir: Path, handlers: dict[str, Callable], cost: dict | None = None):
        self.log_dir, self.handlers = log_dir, handlers
        self.cost = {"charter": 0.01, "plan": 0.03, "activities": 0.02, "driver_labels": 0.005, "task_result": 0.05, "interface_decision": 0.01,
                     "worker_result": 0.05, "review": 0.01, "choose": 0.005, **(cost or {})}
        self.specs: list = []
        self.counts: dict[str, int] = {}
        self.lock = threading.Lock()
        self.running = 0
        self.max_running = 0
        self.starts: list[str] = []  # task ids of task-worker calls, in start order

    def version(self, executor, cwd):
        return "fake-2.0"

    def permission_summary(self, spec):
        return {"mode": "dontAsk", "allowed": spec.tools}

    def log_path(self, run_id, call_id=None):
        return self.log_dir / run_id / f"{call_id}.claude.jsonl"

    def run(self, spec, executor, on_event=None):
        emit = on_event or (lambda e: None)
        title = spec.json_schema["title"]
        with self.lock:
            self.specs.append(spec)
            n = self.counts.get(title, 0)
            self.counts[title] = n + 1
            self.running += 1
            self.max_running = max(self.max_running, self.running)
            if title == "task_result":
                self.starts.append(task_of(spec.prompt) or "?")
        try:
            raw = self.log_path(spec.run_id, spec.call_id)
            raw.parent.mkdir(parents=True, exist_ok=True)
            raw.write_text(json.dumps({"type": "system", "session_id": spec.call_id}) + "\n")
            emit(AgentEvent(type="session_started", summary="fake", data={"session_id": spec.call_id}))
            emit(AgentEvent(type="message", summary=f"{title} #{n}", data={"text": "working"}))
            out = self.handlers[title](spec, n, emit)
            status = Status.ok
            if isinstance(out, tuple):
                out, status = out
            emit(AgentEvent(type="final", summary="done", data={"structured_output": out}))
            return RunResult(run_id=spec.run_id, engine="claude", status=status, structured=out,
                             cost_usd=self.cost.get(title, 0.01), tokens={"input_tokens": 1000, "output_tokens": 50},
                             session_id=spec.resume_session or spec.call_id, log_path=str(raw),
                             model=f"fake-{spec.model}", turns=2, duration_s=0.05,
                             detail="usage limit" if status == Status.usage_limited else None)
        finally:
            with self.lock:
                self.running -= 1


def honest_task_worker(delay: float = 0.0):
    def handler(spec, n, emit):
        tid = task_of(spec.prompt)
        if delay:
            time.sleep(delay)
        write_files(Path(spec.workdir), FILES[tid])
        return {"status": "done", "summary": f"{tid} done", "extra_reads": [], "failure_cause": None}
    return handler


def rule_chooser(spec, n, emit) -> dict:
    """The default fake `choose` handler: picks what the kernel's rule of thumb picks (the old fixed
    rule, a "RULE OF THUMB: <tool> -- <why>" line in every choose prompt), so scenario tests behave as
    before the agent chose."""
    from kernel.choice import RULE_OF_THUMB
    line = next((l for l in spec.prompt.splitlines() if l.startswith(RULE_OF_THUMB)), None)
    if line is None:
        return {"tool": "work_myself", "reason": "no rule of thumb in the prompt"}
    tool, _, why = line[len(RULE_OF_THUMB):].partition(" -- ")
    return {"tool": tool.strip(), "reason": f"the rule of thumb: {why}"}


def chooser(*answers):
    """A scripted `choose` handler: the n-th choose call (first choice, then re-choices) gets answers[n].
    An answer is a tool name or a full dict ({"tool", "reason", "grouping", "parts", "question", "alarm"});
    past the script it follows the rule of thumb. E.g. chooser("divide", "work_myself"),
    chooser({"tool": "ask_for_help", "reason": "r", "question": "Which currency?"})."""
    def handler(spec, n, emit):
        if n >= len(answers):
            return rule_chooser(spec, n, emit)
        a = answers[n]
        return {"tool": a, "reason": f"scripted: {a}"} if isinstance(a, str) else {"reason": "scripted", **a}
    return handler


def default_handlers(**over) -> dict:
    h = {
        "charter": lambda spec, n, emit: CHARTER,
        "choose": rule_chooser,  # one mode: the unit's own choice of tool (kernel/choice.py)
        "plan": lambda spec, n, emit: good_plan(),
        "task_result": honest_task_worker(),
        "interface_decision": lambda spec, n, emit: {"accept": True, "reason": "needed"},
        "s4_proposal": lambda spec, n, emit: {
            "action": "change_approach", "why": "Continue the current bounded recovery.", "details": {}},
        "health_diagnosis": lambda spec, n, emit: {
            "kind": "non_structural", "reason": "Check for a local cause.",
            "fix": {"kind": "re_prompt", "note": "Review the observed failures before the next attempt."}},
        "worker_result": lambda spec, n, emit: (
            [write_files(Path(spec.workdir), f) for f in FILES.values()],
            {"status": "done", "summary": "all of it", "claims": ["did it"]})[1],
        "review": lambda spec, n, emit: {"findings": [], "summary": "fine"},
        "activities": lambda spec, n, emit: kit_activities(),  # Stage 3: the evaluator's inputs
        "driver_labels": kit_labels,
    }
    h.update(over)
    return h
