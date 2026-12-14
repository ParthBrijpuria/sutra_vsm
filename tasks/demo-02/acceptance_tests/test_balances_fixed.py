from decimal import Decimal

from expenses.balances import compute_balances
from expenses.models import Expense

D = Decimal


def exp(paid_by, amount, *among):
    return Expense("x", paid_by=paid_by, amount=D(amount), split_among=tuple(among))


def two_places(d):
    return isinstance(d, Decimal) and d.as_tuple().exponent == -2


def test_payer_who_also_shares_is_owed_the_others_shares():
    b = compute_balances(["Asha", "Ben", "Chen"], [exp("Asha", "90.00", "Asha", "Ben", "Chen")])
    assert b == {"Asha": D("60.00"), "Ben": D("-30.00"), "Chen": D("-30.00")}


def test_hundred_three_ways_uses_split_equally_rounding():
    b = compute_balances(["Asha", "Ben", "Chen"], [exp("Asha", "100.00", "Asha", "Ben", "Chen")])
    assert b == {"Asha": D("66.66"), "Ben": D("-33.33"), "Chen": D("-33.33")}


def test_leftover_paise_follow_split_among_order():
    b = compute_balances(["Asha", "Ben", "Chen"], [exp("Chen", "100.00", "Ben", "Chen", "Asha")])
    # Ben is first in split_among, so his share is 33.34
    assert b == {"Asha": D("-33.33"), "Ben": D("-33.34"), "Chen": D("66.67")}


def test_balances_always_sum_to_zero_and_have_two_places():
    members = ["A", "B", "C", "D"]
    expenses = [exp("A", "100.00", "A", "B", "C"), exp("B", "10.00", "A", "B", "C", "D"),
                exp("C", "0.05", "B", "C", "D"), exp("D", "999.99", "A", "D"), exp("A", "7.00", "B")]
    b = compute_balances(members, expenses)
    assert sum(b.values()) == D("0")
    assert all(two_places(v) for v in b.values())


def test_payer_not_sharing_is_owed_everything():
    b = compute_balances(["Asha", "Ben", "Chen"], [exp("Asha", "60.00", "Ben", "Chen")])
    assert b == {"Asha": D("60.00"), "Ben": D("-30.00"), "Chen": D("-30.00")}


def test_member_with_no_expenses_stays_at_zero():
    b = compute_balances(["Asha", "Ben", "Leaver"], [exp("Asha", "100.00", "Asha", "Ben")])
    assert b["Leaver"] == D("0.00") and two_places(b["Leaver"])
    assert b["Asha"] == D("50.00") and b["Ben"] == D("-50.00")


def test_no_expenses_everyone_zero_with_two_places():
    b = compute_balances(["A", "B"], [])
    assert b == {"A": D("0.00"), "B": D("0.00")}
    assert all(two_places(v) for v in b.values())


def test_multiple_expenses_accumulate():
    b = compute_balances(["A", "B"], [exp("A", "10.00", "A", "B"), exp("B", "30.00", "A", "B")])
    assert b == {"A": D("-10.00"), "B": D("10.00")}
