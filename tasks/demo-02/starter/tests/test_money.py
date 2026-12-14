from decimal import Decimal

import pytest

from expenses.money import format_inr, to_money


def test_to_money_parses_strings_and_ints():
    assert to_money("12.5") == Decimal("12.50")
    assert to_money(7) == Decimal("7.00")


def test_to_money_rejects_floats():
    with pytest.raises(TypeError):
        to_money(0.1)


def test_format_inr():
    assert format_inr("1234.5") == "₹1,234.50"
