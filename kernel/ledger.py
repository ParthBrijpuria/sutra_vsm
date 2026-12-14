"""S3 control, part 1: the budget ledger. Plain code: no model is asked to stay in budget.

It adds up the cost, tokens and turns of every call in the unit. Before each call the
kernel asks what is left; that becomes the call's --max-budget-usd / --max-turns / timeout.
When something is spent, the next call is refused (the unit ends over_budget / timed_out).
Cost on a subscription is Claude's own estimate; it is recorded as such.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

MIN_CALL_USD = 0.01  # below this a call can't do anything useful; refuse instead
MIN_CALL_S = 20


@dataclass
class Ledger:
    budget_usd: float | None
    budget_turns: int | None
    budget_s: float | None
    spent_usd: float = 0.0
    spent_turns: int = 0
    tokens: dict = field(default_factory=dict)
    entries: list[dict] = field(default_factory=list)
    unknown_cost_calls: int = 0  # e.g. Codex reports tokens, not money
    started: float = field(default_factory=time.monotonic)
    elapsed_before: float = 0.0  # time spent before a pause (needs_human), carried over

    def elapsed_s(self) -> float:
        return self.elapsed_before + time.monotonic() - self.started

    def left_usd(self) -> float | None:
        return None if self.budget_usd is None else round(self.budget_usd - self.spent_usd, 6)

    def left_turns(self) -> int | None:
        return None if self.budget_turns is None else self.budget_turns - self.spent_turns

    def left_s(self) -> float | None:
        return None if self.budget_s is None else self.budget_s - self.elapsed_s()

    def refuse_reason(self) -> tuple[str, str] | None:
        """(kind, reason) if the next call must not start, else None."""
        usd, turns, secs = self.left_usd(), self.left_turns(), self.left_s()
        if usd is not None and usd < MIN_CALL_USD:
            return "budget", f"money spent: ${self.spent_usd:.4f} of ${self.budget_usd:.2f} (estimate)"
        if turns is not None and turns <= 0:
            return "turns", f"turns spent: {self.spent_turns} of {self.budget_turns}"
        if secs is not None and secs < MIN_CALL_S:
            return "time", f"time spent: {self.elapsed_s():.0f}s of {self.budget_s:.0f}s"
        return None

    def add(self, call_id: str, purpose: str, cost_usd: float | None, tokens: dict | None,
            turns: int | None) -> dict:
        if cost_usd is None:
            self.unknown_cost_calls += 1
        self.spent_usd = round(self.spent_usd + (cost_usd or 0.0), 6)
        self.spent_turns += turns or 0
        for k, v in (tokens or {}).items():
            self.tokens[k] = self.tokens.get(k, 0) + (v or 0)
        entry = {"call_id": call_id, "purpose": purpose, "cost_usd": cost_usd, "turns": turns,
                 "spent_usd": self.spent_usd, "spent_turns": self.spent_turns,
                 "elapsed_s": round(self.elapsed_s(), 1)}
        self.entries.append(entry)
        return entry

    def summary(self) -> dict:
        return {"budget_usd": self.budget_usd, "spent_usd": self.spent_usd, "cost_is_estimate": True,
                "unknown_cost_calls": self.unknown_cost_calls,
                "budget_turns": self.budget_turns, "spent_turns": self.spent_turns,
                "budget_s": self.budget_s, "elapsed_s": round(self.elapsed_s(), 1), "tokens": self.tokens}
