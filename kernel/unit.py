"""The unit record: the building block every later stage copies.

A unit is kept by the kernel, not by a model. In VSM terms one unit is one viable system
in miniature: S5 (charter) says what it is for, S1 (worker calls) does the work, S3 (ledger
and guard, plain code) holds the limits, S3* (auditor) checks what really happened, and a
small S4 loop (rework) adapts after a failed check. S2 (coordination) has nothing to do
until there are several units (Stage 2+).
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class UnitStatus(str, Enum):
    running = "running"
    done = "done"  # audit passed
    failed = "failed"  # audit still failing after the allowed rework rounds
    needs_human = "needs_human"  # open questions; paused until someone answers
    over_budget = "over_budget"  # real overspend: the ledger refused a call (the budget is gone) or spent more
    # A task's or child's share can't be reserved: what's left is below the floor per share
    # (MIN_TASK_USD / MIN_TASK_TURNS, min_child_usd), though the budget isn't spent (run 62fd9a8d).
    budget_short = "budget_short"
    guard_blocked = "guard_blocked"  # a write outside the run folder
    timed_out = "timed_out"  # per-call or per-unit time limit
    usage_limited = "usage_limited"
    auth_error = "auth_error"
    infra_error = "infra_error"
    cancelled = "cancelled"  # Stage 3: its parent stopped


# Stage 2 adds plan, task, decide; Stage 3 adds activities, drivers, contract, registry, renegotiate
Purpose = Literal["charter", "work", "review", "plan", "task", "decide", "activities", "drivers", "contract",
                  "registry", "renegotiate", "s4", "diagnosis", "restructure", "choose"]


class Call(BaseModel):
    """One engine session. A unit makes several calls in one run; each has its own raw log."""

    call_id: str  # UUID: also the engine session ID for a new session
    purpose: Purpose
    round: int = 0  # work/review: 0 = first attempt, 1.. = rework rounds
    role: str
    engine: str
    model: str | None = None
    session_id: str | None = None
    resumes: str | None = None  # call_id whose session this call continued (rework)
    status: str | None = None
    cost_usd: float | None = None
    tokens: dict | None = None
    turns: int | None = None
    duration_s: float | None = None
    raw_log: str | None = None


class Unit(BaseModel):
    unit_id: str
    parent_unit_id: str | None = None  # None until Stage 3 nests units
    goal: str
    charter: dict | None = None
    status: UnitStatus = UnitStatus.running
    budget: dict = Field(default_factory=dict)
    calls: list[Call] = Field(default_factory=list)
