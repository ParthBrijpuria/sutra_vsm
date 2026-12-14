from datetime import date
from decimal import Decimal

import pytest

import budget
import textstats
import workdays


# --- budget ---------------------------------------------------------------------------------
def test_budget_tracks_spending_and_remaining():
    b = budget.Budget({"food": "100", "rent": 500})
    b.add("food", "30.25", 3)
    b.add("food", Decimal("80"), 9)
    assert b.spent("food") == Decimal("110.25") and str(b.spent("food")) == "110.25"
    assert b.remaining("food") == Decimal("-10.25") and b.remaining("rent") == Decimal("500.00")
    assert b.over() == ["food"]


def test_budget_rejects_bad_input():
    b = budget.Budget({"food": 10})
    with pytest.raises(TypeError):
        b.add("food", 1.5, 1)
    with pytest.raises(ValueError):
        b.add("food", "1.005", 1)
    with pytest.raises(ValueError):
        b.add("food", 0, 1)
    with pytest.raises(ValueError):
        b.add("food", 1, 32)
    with pytest.raises(KeyError):
        b.add("fun", 1, 1)
    with pytest.raises(TypeError):
        budget.Budget({"food": 1.0})


def test_budget_over_is_sorted():
    b = budget.Budget({"b": 1, "a": 1, "c": 5})
    b.add("b", 2, 1)
    b.add("a", 2, 1)
    assert b.over() == ["a", "b"]


# --- textstats ------------------------------------------------------------------------------
def test_stats_counts_lines_words_chars():
    assert textstats.stats("") == {"lines": 0, "words": 0, "chars": 0}
    assert textstats.stats("a b\nc") == {"lines": 2, "words": 3, "chars": 5}
    assert textstats.stats("one\n") == {"lines": 1, "words": 1, "chars": 4}


def test_top_words_lowercase_letters_and_ties():
    text = "The cat and the dog. Dog's day; THE end, cat!"
    assert textstats.top_words(text, 3) == [("the", 3), ("cat", 2), ("and", 1)]
    assert textstats.top_words("b a", 5) == [("a", 1), ("b", 1)]
    assert ("dog's", 1) in textstats.top_words(text, 10)


# --- workdays -------------------------------------------------------------------------------
def test_add_workdays_skips_weekends_and_holidays():
    fri = date(2024, 3, 1)
    assert workdays.add_workdays(fri, 1) == date(2024, 3, 4)
    assert workdays.add_workdays(fri, 1, holidays=[date(2024, 3, 4)]) == date(2024, 3, 5)
    assert workdays.add_workdays(date(2024, 3, 4), -1) == fri
    assert workdays.add_workdays(date(2024, 3, 2), 0) == date(2024, 3, 2)


def test_count_workdays_half_open():
    assert workdays.count_workdays(date(2024, 3, 1), date(2024, 3, 8)) == 5
    assert workdays.count_workdays(date(2024, 3, 8), date(2024, 3, 1)) == 0
    assert workdays.count_workdays(date(2024, 3, 1), date(2024, 3, 8), holidays=[date(2024, 3, 5)]) == 4


def test_parse_holidays_ignores_comments_and_names_bad_lines():
    assert workdays.parse_holidays("# h\n\n2024-12-25\n2024-12-26\n") == [date(2024, 12, 25), date(2024, 12, 26)]
    with pytest.raises(ValueError, match="3"):
        workdays.parse_holidays("2024-01-01\n\nnot-a-date\n")
