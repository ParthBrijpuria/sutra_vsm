"""Who owes whom: net balance per group member."""

from decimal import Decimal

from expenses.models import Expense


def compute_balances(members: list[str], expenses: list[Expense]) -> dict[str, Decimal]:
    """Net balance per member, in rupees.

    Positive means the group owes this member money; negative means they owe the group.
    Every member in `members` appears in the result, even with no expenses.
    """
    balances = {m: Decimal("0.00") for m in members}
    for e in expenses:
        share = e.amount / len(e.split_among)
        for person in e.split_among:
            balances[person] -= share
        balances[e.paid_by] += share
    return balances
