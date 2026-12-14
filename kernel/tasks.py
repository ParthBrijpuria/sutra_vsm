"""Demo task folders: task.yaml, prompt.md, starter/, acceptance_tests/, change.md?, notes.md."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from kernel.config import TASKS


class TaskLimits(BaseModel):
    timeout_s: int = 900
    max_turns: int | None = 40
    max_budget_usd: float | None = 2.0
    memory_mb: int = 4096
    max_processes: int = 64
    # Stage 1 (unit mode). max_budget_usd is the whole unit's money budget; timeout_s is per call.
    max_rework: int = 2  # rework rounds after a failed audit
    unit_timeout_s: int | None = None  # whole unit; default 3 x timeout_s
    unit_max_turns: int | None = None  # all calls together; default 2 x max_turns
    # Stage 2 (delegate mode; docs/stage2_plan.md)
    delegate_min_checks: int = 8  # auto: this many done checks (and 3+ files) make a delegate candidate
    max_tasks: int = 8  # a plan with more tasks is invalid
    max_parallel: int = 3  # workers at once (engines.yaml scheduler.concurrency may lower it)
    task_rework: int = 1  # rework rounds per task after its own check fails
    max_replans: int = 1  # replan calls after a task fails
    integration_rounds: int = 2  # fix-task rounds after the whole-result audit fails


class Task(BaseModel):
    id: str
    size: str
    language: str
    role: str | None = None  # informational: a unit always uses the charter/worker/reviewer roles
    limits: TaskLimits = Field(default_factory=TaskLimits)
    path: Path

    @property
    def starter(self) -> Path:
        return self.path / "starter"

    @property
    def acceptance(self) -> Path:
        return self.path / "acceptance_tests"

    def prompt(self) -> str:
        return (self.path / "prompt.md").read_text(encoding="utf-8").strip()

    def change(self) -> str | None:
        p = self.path / "change.md"
        return p.read_text(encoding="utf-8").strip() if p.exists() else None


def load_task(task_id: str, root: Path = TASKS) -> Task:
    return load_task_dir(root / task_id)


def load_task_dir(path: Path) -> Task:
    with open(path / "task.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return Task(**data, path=path)


GOAL_TASK_ID = "goal"  # a run started from a free-text prompt, not a demo task


def goal_task(goal: str, folder: Path) -> Task:
    """A task made on the fly from someone's own words: an empty starting folder, no hidden
    acceptance tests (the unit's own audit is the only check), default limits. Written to
    `folder` (var/runs/<run_id>/task) so the run can be continued and replayed."""
    goal = goal.strip()
    if not goal:
        raise ValueError("empty goal")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.md").write_text(goal + "\n", encoding="utf-8")
    limits = TaskLimits().model_dump()
    (folder / "task.yaml").write_text(yaml.safe_dump({"id": GOAL_TASK_ID, "size": "unknown", "language": "any",
                                                      "limits": limits}, sort_keys=False), encoding="utf-8")
    return load_task_dir(folder)


def list_tasks(root: Path = TASKS) -> list[str]:
    return sorted(p.name for p in root.iterdir() if (p / "task.yaml").exists())
