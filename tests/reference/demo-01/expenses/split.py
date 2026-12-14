"""Reference solution for demo-01 (never shipped inside tasks/)."""

from decimal import Decimal

from expenses.money import PAISE, to_money


def split_equally(total, people) -> dict[str, Decimal]:
    amount = to_money(total)
    if amount < 0:
        raise ValueError("total must not be negative")
    if not people:
        raise ValueError("need at least one person")
    if len(set(people)) != len(people):
        raise ValueError("duplicate names")
    paise = int(amount / PAISE)
    base, extra = divmod(paise, len(people))
    return {p: (Decimal(base + (1 if i < extra else 0)) * PAISE).quantize(PAISE) for i, p in enumerate(people)}
