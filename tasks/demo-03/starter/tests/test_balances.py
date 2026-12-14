from decimal import Decimal

from expenses.balances import compute_balances
from expenses.models import Expense


def test_paying_for_someone_else():
    e = Expense("tickets", paid_by="Asha", amount=Decimal("50.00"), split_among=("Ben",))
    assert compute_balances(["Asha", "Ben"], [e]) == {"Asha": Decimal("50.00"), "Ben": Decimal("-50.00")}


def test_no_expenses():
    assert compute_balances(["Asha"], []) == {"Asha": Decimal("0.00")}


def test_hundred_three_ways_sums_to_zero():
    e = Expense("dinner", paid_by="Asha", amount=Decimal("100.00"), split_among=("Asha", "Ben", "Chen"))
    b = compute_balances(["Asha", "Ben", "Chen"], [e])
    assert b == {"Asha": Decimal("66.66"), "Ben": Decimal("-33.33"), "Chen": Decimal("-33.33")}
