"""Reference solution for demo-02 (never shipped inside tasks/)."""

from decimal import Decimal

from expenses.models import Expense
from expenses.split import split_equally


def compute_balances(members: list[str], expenses: list[Expense]) -> dict[str, Decimal]:
    balances = {m: Decimal("0.00") for m in members}
    for e in expenses:
        for person, share in split_equally(e.amount, list(e.split_among)).items():
            balances[person] -= share
        balances[e.paid_by] += e.amount
    return {m: v.quantize(Decimal("0.01")) for m, v in balances.items()}
