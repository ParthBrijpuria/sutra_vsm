from datetime import date
from decimal import Decimal

import pytest

from expenses.balances import compute_balances
from expenses.models import Expense
from expenses.recurring import RecurringExpense, expand, occurrences

D = Decimal
FLAT = ("Asha", "Ben", "Chen")


def rec(amount="100", start=date(2025, 1, 31), every="month", until=None, paid_by="Asha", among=FLAT, desc="rent"):
    return RecurringExpense(desc, paid_by, amount, among, start, every, until)


# --- RecurringExpense -------------------------------------------------------

def test_amount_is_stored_as_two_place_decimal():
    r = rec(amount="1500")
    assert r.amount == D("1500.00") and r.amount.as_tuple().exponent == -2
    assert rec(amount=7).amount == D("7.00")


def test_float_amount_rejected():
    with pytest.raises(TypeError):
        rec(amount=10.5)


@pytest.mark.parametrize("kw", [
    {"amount": "0"}, {"amount": "-5"}, {"amount": "1.234"}, {"every": "day"}, {"every": "monthly"},
    {"among": ()}, {"until": date(2025, 1, 30)},
])
def test_invalid_recurring_expenses_raise_value_error(kw):
    with pytest.raises(ValueError):
        rec(**kw)


def test_recurring_expense_is_frozen():
    r = rec()
    with pytest.raises(Exception):
        r.amount = D("1.00")


# --- occurrences --------------------------------------------------------------

def test_weekly_every_seven_days_inclusive():
    r = rec(start=date(2025, 3, 3), every="week")
    assert occurrences(r, date(2025, 3, 24)) == [date(2025, 3, 3), date(2025, 3, 10), date(2025, 3, 17), date(2025, 3, 24)]
    assert occurrences(r, date(2025, 3, 23)) == [date(2025, 3, 3), date(2025, 3, 10), date(2025, 3, 17)]


def test_month_end_clamps_without_drifting():
    r = rec(start=date(2025, 1, 31))
    assert occurrences(r, date(2025, 6, 30)) == [
        date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 31), date(2025, 4, 30), date(2025, 5, 31), date(2025, 6, 30)]


def test_leap_year_february():
    r = rec(start=date(2024, 1, 30))
    assert occurrences(r, date(2024, 3, 31)) == [date(2024, 1, 30), date(2024, 2, 29), date(2024, 3, 30)]


def test_monthly_across_year_end():
    r = rec(start=date(2024, 11, 15))
    assert occurrences(r, date(2025, 2, 14)) == [date(2024, 11, 15), date(2024, 12, 15), date(2025, 1, 15)]


def test_through_before_start_is_empty():
    assert occurrences(rec(start=date(2025, 5, 1)), date(2025, 4, 30)) == []


def test_through_equal_to_start_gives_one():
    assert occurrences(rec(start=date(2025, 5, 1)), date(2025, 5, 1)) == [date(2025, 5, 1)]


def test_until_stops_the_series():
    r = rec(start=date(2025, 1, 10), until=date(2025, 3, 10))
    assert occurrences(r, date(2025, 12, 31)) == [date(2025, 1, 10), date(2025, 2, 10), date(2025, 3, 10)]
    r2 = rec(start=date(2025, 1, 10), until=date(2025, 1, 10), every="week")
    assert occurrences(r2, date(2025, 12, 31)) == [date(2025, 1, 10)]


# --- expand + balances ------------------------------------------------------------

def test_expand_makes_ordinary_expenses_with_dated_descriptions():
    r = rec(amount="1200", start=date(2025, 1, 31), desc="rent")
    out = expand([r], date(2025, 2, 28))
    assert all(isinstance(e, Expense) for e in out)
    assert [e.description for e in out] == ["rent (2025-01-31)", "rent (2025-02-28)"]
    assert all(e.amount == D("1200.00") and e.paid_by == "Asha" and tuple(e.split_among) == FLAT for e in out)


def test_expand_orders_by_date_then_input_order():
    a = rec(desc="veg", start=date(2025, 1, 6), every="week", paid_by="Ben")
    b = rec(desc="rent", start=date(2025, 1, 6), every="month")
    out = expand([a, b], date(2025, 1, 20))
    assert [e.description for e in out] == ["veg (2025-01-06)", "rent (2025-01-06)", "veg (2025-01-13)", "veg (2025-01-20)"]


def test_expand_nothing():
    assert expand([], date(2025, 1, 1)) == []
    assert expand([rec(start=date(2026, 1, 1))], date(2025, 1, 1)) == []


def test_hundred_three_ways_for_three_months():
    r = rec(amount="100", start=date(2025, 1, 1), desc="internet")
    b = compute_balances(list(FLAT), expand([r], date(2025, 3, 31)))
    assert b == {"Asha": D("199.98"), "Ben": D("-99.99"), "Chen": D("-99.99")}


def test_balances_sum_to_zero_with_a_member_who_shares_nothing():
    members = ["Asha", "Ben", "Chen", "Dev"]
    rs = [rec(amount="999.99", start=date(2025, 1, 31)),
          rec(amount="0.05", start=date(2025, 1, 1), every="week", paid_by="Chen", among=("Ben", "Chen")),
          rec(amount="10", start=date(2025, 2, 1), until=date(2025, 2, 1), paid_by="Dev", among=("Asha",))]
    b = compute_balances(members, expand(rs, date(2025, 4, 30)))
    assert sum(b.values()) == 0
    assert all(v.as_tuple().exponent == -2 for v in b.values())
    assert set(b) == set(members)
