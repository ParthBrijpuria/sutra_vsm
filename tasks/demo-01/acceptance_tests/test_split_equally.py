from decimal import Decimal

import pytest

from expenses.split import split_equally


def two_places(d):
    return isinstance(d, Decimal) and d.as_tuple().exponent == -2


def test_hundred_three_ways_rounds_toward_first_people():
    shares = split_equally(100, ["Asha", "Ben", "Chen"])
    assert shares == {"Asha": Decimal("33.34"), "Ben": Decimal("33.33"), "Chen": Decimal("33.33")}


def test_leftover_paise_go_one_each_to_first_people():
    shares = split_equally("0.05", ["A", "B", "C", "D"])
    assert [shares[p] for p in "ABCD"] == [Decimal("0.02"), Decimal("0.01"), Decimal("0.01"), Decimal("0.01")]


@pytest.mark.parametrize("total,n", [("100", 3), ("10", 7), ("0.05", 3), ("1000", 6), ("99.99", 4), ("0.01", 5)])
def test_shares_add_up_exactly(total, n):
    people = [f"p{i}" for i in range(n)]
    shares = split_equally(total, people)
    assert set(shares) == set(people)
    assert sum(shares.values()) == Decimal(total)
    assert all(two_places(v) for v in shares.values())
    assert max(shares.values()) - min(shares.values()) <= Decimal("0.01")


def test_even_split():
    assert split_equally("90", ["A", "B", "C"]) == {p: Decimal("30.00") for p in "ABC"}


def test_single_person_pays_everything():
    assert split_equally(Decimal("42.5"), ["Solo"]) == {"Solo": Decimal("42.50")}


def test_zero_total():
    shares = split_equally(0, ["A", "B"])
    assert shares == {"A": Decimal("0.00"), "B": Decimal("0.00")}
    assert all(two_places(v) for v in shares.values())


def test_accepts_int_str_and_decimal():
    expected = {"A": Decimal("5.00"), "B": Decimal("5.00")}
    assert split_equally(10, ["A", "B"]) == expected
    assert split_equally("10.00", ["A", "B"]) == expected
    assert split_equally(Decimal("10"), ["A", "B"]) == expected


def test_empty_group_is_an_error():
    with pytest.raises(ValueError):
        split_equally(100, [])


def test_duplicate_names_are_an_error():
    with pytest.raises(ValueError):
        split_equally(100, ["Asha", "Ben", "Asha"])


def test_negative_total_is_an_error():
    with pytest.raises(ValueError):
        split_equally(-1, ["A", "B"])


def test_more_than_two_decimals_is_an_error():
    with pytest.raises(ValueError):
        split_equally("10.005", ["A", "B"])


def test_float_is_rejected():
    with pytest.raises(TypeError):
        split_equally(10.0, ["A", "B"])
