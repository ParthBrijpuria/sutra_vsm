"""S3 control, part 1: the budget ledger. Plain code: no model is asked to stay in budget.

It adds up the cost, tokens and turns of every call in the unit. Before each call the
kernel asks what is left; that becomes the call's --max-budget-usd / --max-turns / timeout.
When something is spent, the next call is refused (the unit ends over_budget / timed_out).
Cost on a subscription is Claude's own estimate; it is recorded as such.

Stage 2: several workers run at once, so a call first RESERVES its share (money and turns)
and SETTLES it when it ends; what is reserved counts as spent for everyone else. All of it
is behind one lock, so two threads can never both take the last dollar.
"""

from __future__ import annotations

import threading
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
    reserved: dict = field(default_factory=dict)  # call_id -> {"usd", "turns"} held by running calls
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)

    def elapsed_s(self) -> float:
        return self.elapsed_before + time.monotonic() - self.started

    def held_usd(self) -> float:
        return round(sum(r["usd"] or 0.0 for r in self.reserved.values()), 6)

    def held_turns(self) -> int:
        return sum(r["turns"] or 0 for r in self.reserved.values())

    def left_usd(self) -> float | None:
        with self._lock:
            if self.budget_usd is None:
                return None
            return round(self.budget_usd - self.spent_usd - self.held_usd(), 6)

    def left_turns(self) -> int | None:
        with self._lock:
            return None if self.budget_turns is None else self.budget_turns - self.spent_turns - self.held_turns()

    def left_s(self) -> float | None:
        return None if self.budget_s is None else self.budget_s - self.elapsed_s()

    def refuse_reason(self) -> tuple[str, str] | None:
        """(kind, reason) if the next call must not start, else None."""
        with self._lock:
            usd, turns, secs = self.left_usd(), self.left_turns(), self.left_s()
            held = f" (${self.held_usd():.2f} held by running calls)" if self.reserved else ""
            if usd is not None and usd < MIN_CALL_USD:
                return "budget", f"money spent: ${self.spent_usd:.4f} of ${self.budget_usd:.2f} (estimate){held}"
            if turns is not None and turns <= 0:
                return "turns", f"turns spent: {self.spent_turns} of {self.budget_turns}" + (
                    f" ({self.held_turns()} held by running calls)" if self.reserved else "")
            if secs is not None and secs < MIN_CALL_S:
                return "time", f"time spent: {self.elapsed_s():.0f}s of {self.budget_s:.0f}s"
            return None

    def reserve(self, call_id: str, usd: float | None = None, turns: int | None = None
                ) -> tuple[dict | None, tuple[str, str] | None]:
        """Atomically check and hold a share for one call. `usd`/`turns` None = everything that's
        left (a lone call, as in Stage 1). A share that is asked for is held in full or not at
        all: a worker cut to a fraction of its share would just be stopped half-way.
        Returns (reservation, None) or (None, (kind, reason))."""
        with self._lock:
            refused = self.refuse_reason()
            if refused:
                return None, refused
            left_u, left_t = self.left_usd(), self.left_turns()
            held = f"${self.held_usd():.2f} held by running calls" if self.reserved else "nothing held"
            if usd is not None and left_u is not None and usd > left_u + 1e-9:
                return None, ("budget", f"this call's share ${usd:.2f} doesn't fit: ${left_u:.2f} free of "
                                        f"${self.budget_usd:.2f} (${self.spent_usd:.4f} spent, {held})")
            if turns is not None and left_t is not None and turns > left_t:
                return None, ("turns", f"this call's share of {turns} turns doesn't fit: {left_t} free")
            res = {"usd": left_u if usd is None else usd, "turns": left_t if turns is None else turns}
            self.reserved[call_id] = res
            return dict(res), None

    def settle(self, call_id: str, purpose: str, cost_usd: float | None, tokens: dict | None,
               turns: int | None) -> dict:
        """The call ended: drop its hold, book what it really spent."""
        with self._lock:
            held = self.reserved.pop(call_id, None)
            entry = self._book(call_id, purpose, cost_usd, tokens, turns)
            if held is not None:
                entry["reserved_usd"], entry["reserved_turns"] = held["usd"], held["turns"]
            return entry

    def release(self, call_id: str) -> None:
        """Drop a hold without booking anything (the call never ran)."""
        with self._lock:
            self.reserved.pop(call_id, None)

    def grow(self, call_id: str, usd: float) -> bool:
        """Stage 3: change a held share (a child's carve) by usd. Growing must fit what's free."""
        with self._lock:
            r = self.reserved.get(call_id)
            if r is None or r["usd"] is None:
                return False
            left = self.left_usd()
            if usd > 0 and left is not None and usd > left + 1e-9:
                return False
            if r["usd"] + usd < 0:
                return False
            r["usd"] = round(r["usd"] + usd, 6)
            return True

    def grow_budget(self, usd: float) -> bool:
        """Stage 3: a child's budget moved by its parent (renegotiation). Shrinking can't take
        money already spent or held."""
        with self._lock:
            if self.budget_usd is None:
                return False
            if usd < 0 and (self.left_usd() or 0) + usd < -1e-9:
                return False
            self.budget_usd = round(self.budget_usd + usd, 6)
            return True

    def add(self, call_id: str, purpose: str, cost_usd: float | None, tokens: dict | None,
            turns: int | None) -> dict:
        return self.settle(call_id, purpose, cost_usd, tokens, turns)

    def _book(self, call_id, purpose, cost_usd, tokens, turns) -> dict:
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
        with self._lock:
            return self._summary()

    def _summary(self) -> dict:
        return {"budget_usd": self.budget_usd, "spent_usd": self.spent_usd, "cost_is_estimate": True,
                "unknown_cost_calls": self.unknown_cost_calls,
                "budget_turns": self.budget_turns, "spent_turns": self.spent_turns,
                "budget_s": self.budget_s, "elapsed_s": round(self.elapsed_s(), 1), "tokens": self.tokens}
