from decimal import Decimal

from expenses.balances import compute_balances
from expenses.models import Expense


def test_paying_for_someone_else():
    e = Expense("tickets", paid_by="Asha", amount=Decimal("50.00"), split_among=("Ben",))
    assert compute_balances(["Asha", "Ben"], [e]) == {"Asha": Decimal("50.00"), "Ben": Decimal("-50.00")}


def test_no_expenses():
    assert compute_balances(["Asha"], []) == {"Asha": Decimal("0.00")}
