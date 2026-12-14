"""Reference solution for demo-04: an expense-sharing ledger."""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_DOWN, Decimal, InvalidOperation

PAISE = Decimal("0.01")


def money(value) -> Decimal:
    if isinstance(value, (bool, float)) or not isinstance(value, (int, str, Decimal)):
        raise TypeError(f"amount must be int, str or Decimal, not {type(value).__name__}")
    try:
        d = Decimal(value.strip()) if isinstance(value, str) else Decimal(value)
    except InvalidOperation:
        raise ValueError(f"not an amount: {value!r}") from None
    if not d.is_finite() or d != d.quantize(PAISE):
        raise ValueError(f"not an amount with at most two decimal places: {value!r}")
    return d.quantize(PAISE)


def equal_shares(amount: Decimal, people: list[str]) -> dict[str, Decimal]:
    paise = int(amount / PAISE)
    base, extra = divmod(paise, len(people))
    return {p: Decimal(base + (1 if i < extra else 0)) * PAISE for i, p in enumerate(people)}


class Ledger:
    def __init__(self):
        self._users: list[str] = []
        self._groups: dict[str, list[str]] = {}
        # group -> person -> net (positive: is owed)
        self._net: dict[str, dict[str, Decimal]] = {}
        self._next_id = 1

    # -- users & groups --------------------------------------------------------
    def add_user(self, name: str) -> None:
        if name in self._users:
            raise ValueError(f"user {name!r} already exists")
        self._users.append(name)

    def _user(self, name: str) -> str:
        if name not in self._users:
            raise KeyError(name)
        return name

    def _group(self, group: str) -> list[str]:
        if group not in self._groups:
            raise KeyError(group)
        return self._groups[group]

    def create_group(self, group: str, members) -> None:
        members = list(members)
        if group in self._groups:
            raise ValueError(f"group {group!r} already exists")
        for m in members:
            if m not in self._users:
                raise ValueError(f"unknown user {m!r}")
        if len(set(members)) != len(members):
            raise ValueError("a member is listed twice")
        self._groups[group] = members
        self._net[group] = defaultdict(lambda: Decimal("0.00"))

    def add_member(self, group: str, user: str) -> None:
        g = self._group(group)
        self._user(user)
        if user in g:
            raise ValueError(f"{user!r} is already in {group!r}")
        g.append(user)

    def remove_member(self, group: str, user: str) -> None:
        g = self._group(group)
        self._user(user)
        if user not in g:
            raise ValueError(f"{user!r} is not in {group!r}")
        if self._net[group][user] != 0:
            raise ValueError(f"{user!r} can't leave with a balance of {self._net[group][user]}")
        g.remove(user)

    def members(self, group: str) -> list[str]:
        return list(self._group(group))

    def _member(self, group: str, user: str) -> str:
        self._user(user)
        if user not in self._group(group):
            raise ValueError(f"{user!r} is not a member of {group!r}")
        return user

    # -- expenses ----------------------------------------------------------------
    def add_expense(self, group, paid_by, amount, split="equal", among=None, shares=None) -> int:
        g = self._group(group)
        self._member(group, paid_by)
        total = money(amount)
        if total <= 0:
            raise ValueError("amount must be greater than zero")
        if split == "equal":
            people = list(g) if among is None else list(among)
            if not people:
                raise ValueError("nobody to share the expense")
            if len(set(people)) != len(people):
                raise ValueError("a person is listed twice")
            for p in people:
                self._member(group, p)
            parts = equal_shares(total, people)
        elif split == "exact":
            parts = {self._member(group, p): money(v) for p, v in (shares or {}).items()}
            if not parts or any(v < 0 for v in parts.values()):
                raise ValueError("exact shares must be non-negative")
            if sum(parts.values()) != total:
                raise ValueError("exact shares don't add up to the amount")
        elif split == "percent":
            pcts = {self._member(group, p): money(v) for p, v in (shares or {}).items()}
            if not pcts or any(v < 0 for v in pcts.values()):
                raise ValueError("percentages must be non-negative")
            if sum(pcts.values()) != 100:
                raise ValueError("percentages don't add up to 100")
            parts = {p: (total * v / 100).quantize(PAISE, rounding=ROUND_DOWN) for p, v in pcts.items()}
            left = int((total - sum(parts.values())) / PAISE)
            for p in list(parts)[:left]:
                parts[p] += PAISE
        else:
            raise ValueError(f"unknown split {split!r}")
        net = self._net[group]
        for p, share in parts.items():
            net[p] -= share
        net[paid_by] += total
        eid = self._next_id
        self._next_id += 1
        return eid

    # -- balances & settling ------------------------------------------------------
    def balances(self, group: str) -> dict[str, Decimal]:
        g = self._group(group)
        return {m: self._net[group][m].quantize(PAISE) for m in g}

    def settle_up(self, group, payer, payee, amount) -> None:
        self._member(group, payer)
        self._member(group, payee)
        if payer == payee:
            raise ValueError("payer and payee must be different")
        amt = money(amount)
        if amt <= 0:
            raise ValueError("amount must be greater than zero")
        self._net[group][payer] += amt
        self._net[group][payee] -= amt

    def suggest_settlements(self, group: str) -> list[tuple[str, str, Decimal]]:
        bal = self.balances(group)
        debtors = sorted(([p, -v] for p, v in bal.items() if v < 0), key=lambda x: (-x[1], x[0]))
        creditors = sorted(([p, v] for p, v in bal.items() if v > 0), key=lambda x: (-x[1], x[0]))
        out = []
        while debtors and creditors:
            d, c = debtors[0], creditors[0]
            pay = min(d[1], c[1])
            out.append((d[0], c[0], pay))
            d[1] -= pay
            c[1] -= pay
            if d[1] == 0:
                debtors.pop(0)
            if c[1] == 0:
                creditors.pop(0)
            debtors.sort(key=lambda x: (-x[1], x[0]))
            creditors.sort(key=lambda x: (-x[1], x[0]))
        return out

    def user_balance(self, user: str) -> Decimal:
        self._user(user)
        return sum((self._net[g][user] for g in self._groups), Decimal("0.00")).quantize(PAISE)
