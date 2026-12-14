"""Reference solution for demo-03 (never shipped inside tasks/)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from expenses.models import Expense
from expenses.money import to_money


@dataclass(frozen=True)
class RecurringExpense:
    description: str
    paid_by: str
    amount: Decimal
    split_among: tuple[str, ...]
    start: date
    every: str
    until: date | None = None

    def __post_init__(self):
        amount = to_money(self.amount)
        if amount <= 0:
            raise ValueError("amount must be greater than zero")
        object.__setattr__(self, "amount", amount)
        object.__setattr__(self, "split_among", tuple(self.split_among))
        if self.every not in ("week", "month"):
            raise ValueError(f"every must be 'week' or 'month', not {self.every!r}")
        if not self.split_among:
            raise ValueError("split_among must not be empty")
        if self.until is not None and self.until < self.start:
            raise ValueError("until is before start")


def _month_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def occurrences(recurring: RecurringExpense, through: date) -> list[date]:
    last = through if recurring.until is None else min(through, recurring.until)
    out: list[date] = []
    if last < recurring.start:
        return out
    if recurring.every == "week":
        d = recurring.start
        while d <= last:
            out.append(d)
            d += timedelta(days=7)
        return out
    y, m, day = recurring.start.year, recurring.start.month, recurring.start.day
    while True:
        d = _month_day(y, m, day)
        if d > last:
            return out
        out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def expand(recurring_list: list[RecurringExpense], through: date) -> list[Expense]:
    items = []
    for i, r in enumerate(recurring_list):
        for d in occurrences(r, through):
            items.append((d, i, Expense(f"{r.description} ({d.isoformat()})", r.paid_by, r.amount, r.split_among)))
    items.sort(key=lambda t: (t[0], t[1]))
    return [e for _d, _i, e in items]
