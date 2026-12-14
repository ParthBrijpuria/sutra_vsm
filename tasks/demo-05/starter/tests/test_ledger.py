from decimal import Decimal

import pytest

from sharing import Ledger

D = Decimal


def two_places(d):
    return isinstance(d, Decimal) and d.as_tuple().exponent == -2


@pytest.fixture
def led():
    l = Ledger()
    for u in ("Asha", "Ben", "Chen", "Dev"):
        l.add_user(u)
    l.create_group("flat", ["Asha", "Ben", "Chen"])
    return l


def apply(led, group, payments):
    for payer, payee, amount in payments:
        led.settle_up(group, payer, payee, amount)


# --- users, groups, membership ----------------------------------------------------

def test_duplicate_user_and_group(led):
    with pytest.raises(ValueError):
        led.add_user("Asha")
    with pytest.raises(ValueError):
        led.create_group("flat", [])


def test_create_group_validation(led):
    with pytest.raises(ValueError):
        led.create_group("g1", ["Asha", "Zed"])
    with pytest.raises(ValueError):
        led.create_group("g2", ["Asha", "Asha"])


def test_unknown_group_or_user_is_key_error(led):
    with pytest.raises(KeyError):
        led.balances("nope")
    with pytest.raises(KeyError):
        led.add_member("flat", "Zed")
    with pytest.raises(KeyError):
        led.user_balance("Zed")


def test_members_in_join_order(led):
    led.add_member("flat", "Dev")
    assert led.members("flat") == ["Asha", "Ben", "Chen", "Dev"]
    with pytest.raises(ValueError):
        led.add_member("flat", "Dev")


def test_empty_group(led):
    led.create_group("empty", [])
    assert led.balances("empty") == {}
    assert led.suggest_settlements("empty") == []
    with pytest.raises(ValueError):
        led.add_expense("empty", "Asha", "10")  # payer isn't a member
    led.add_member("empty", "Dev")
    led.remove_member("empty", "Dev")
    assert led.members("empty") == []


# --- money input -----------------------------------------------------------------

def test_float_amount_is_type_error(led):
    with pytest.raises(TypeError):
        led.add_expense("flat", "Asha", 10.5)
    with pytest.raises(TypeError):
        led.add_expense("flat", "Asha", True)


@pytest.mark.parametrize("amount", ["0", "-5", "1.234", "abc", "NaN"])
def test_bad_amounts_are_value_error(led, amount):
    with pytest.raises(ValueError):
        led.add_expense("flat", "Asha", amount)


def test_expense_ids_are_unique_ints(led):
    a = led.add_expense("flat", "Asha", 30)
    b = led.add_expense("flat", "Ben", "30.00")
    assert isinstance(a, int) and isinstance(b, int) and a != b


# --- splits ----------------------------------------------------------------------

def test_hundred_three_ways_equal(led):
    led.add_expense("flat", "Asha", "100")
    b = led.balances("flat")
    assert b == {"Asha": D("66.66"), "Ben": D("-33.33"), "Chen": D("-33.33")}
    assert all(two_places(v) for v in b.values())


def test_equal_leftover_paise_follow_among_order(led):
    led.add_expense("flat", "Chen", "100", among=["Ben", "Chen", "Asha"])
    assert led.balances("flat") == {"Asha": D("-33.33"), "Ben": D("-33.34"), "Chen": D("66.67")}


def test_equal_among_subset_and_payer_not_sharing(led):
    led.add_expense("flat", "Asha", "50", among=["Ben"])
    assert led.balances("flat") == {"Asha": D("50.00"), "Ben": D("-50.00"), "Chen": D("0.00")}


def test_exact_split(led):
    led.add_expense("flat", "Ben", "90", split="exact", shares={"Asha": "20", "Ben": "30", "Chen": "40"})
    assert led.balances("flat") == {"Asha": D("-20.00"), "Ben": D("60.00"), "Chen": D("-40.00")}


@pytest.mark.parametrize("shares", [{"Asha": "20", "Ben": "30"}, {"Asha": "100", "Ben": "-10"}, {"Asha": "90", "Dev": "0"}])
def test_exact_split_must_match_and_be_members(led, shares):
    with pytest.raises(ValueError):
        led.add_expense("flat", "Ben", "90", split="exact", shares=shares)


def test_percent_split_rounds_down_and_hands_out_leftover_in_order(led):
    led.add_expense("flat", "Asha", "100", split="percent", shares={"Chen": "33.33", "Ben": "33.33", "Asha": "33.34"})
    # 33.33 / 33.33 / 33.34 exactly: no leftover
    assert led.balances("flat") == {"Asha": D("66.66"), "Ben": D("-33.33"), "Chen": D("-33.33")}
    led2 = Ledger()
    for u in ("A", "B", "C"):
        led2.add_user(u)
    led2.create_group("g", ["A", "B", "C"])
    led2.add_expense("g", "A", "10", split="percent", shares={"C": 33, "B": 33, "A": 34})
    # 3.30 / 3.30 / 3.40 -> no leftover; now an uneven one: 0.10 at 33/33/34 -> 0.03/0.03/0.03 + 1 paisa to C
    led2.add_expense("g", "A", "0.10", split="percent", shares={"C": 33, "B": 33, "A": 34})
    assert led2.balances("g") == {"A": D("6.67"), "B": D("-3.33"), "C": D("-3.34")}


@pytest.mark.parametrize("shares", [{"Asha": 50, "Ben": 40}, {"Asha": "50.001", "Ben": "49.999"}, {"Asha": 110, "Ben": -10}])
def test_percent_must_total_100(led, shares):
    with pytest.raises(ValueError):
        led.add_expense("flat", "Asha", "100", split="percent", shares=shares)


def test_unknown_split_and_empty_among(led):
    with pytest.raises(ValueError):
        led.add_expense("flat", "Asha", "10", split="shares")
    with pytest.raises(ValueError):
        led.add_expense("flat", "Asha", "10", among=[])
    with pytest.raises(ValueError):
        led.add_expense("flat", "Asha", "10", among=["Dev"])  # not a member


# --- balances, leaving, settling ----------------------------------------------------

def test_balances_always_sum_to_zero(led):
    led.add_member("flat", "Dev")
    led.add_expense("flat", "Asha", "999.99")
    led.add_expense("flat", "Ben", "0.05", among=["Chen", "Dev"])
    led.add_expense("flat", "Dev", "77.77", split="percent", shares={"Asha": "12.5", "Ben": "87.5"})
    led.add_expense("flat", "Chen", "1", split="exact", shares={"Dev": "1"})
    b = led.balances("flat")
    assert sum(b.values()) == 0 and all(two_places(v) for v in b.values())


def test_member_with_balance_cannot_leave(led):
    led.add_expense("flat", "Asha", "90")
    with pytest.raises(ValueError):
        led.remove_member("flat", "Ben")


def test_member_leaves_after_settling_and_history_stays(led):
    led.add_expense("flat", "Asha", "90")
    led.settle_up("flat", "Ben", "Asha", "30")
    led.remove_member("flat", "Ben")
    assert led.members("flat") == ["Asha", "Chen"]
    assert led.balances("flat") == {"Asha": D("30.00"), "Chen": D("-30.00")}
    assert led.user_balance("Ben") == D("0.00")
    with pytest.raises(ValueError):
        led.add_expense("flat", "Asha", "10", among=["Ben"])
    led.add_member("flat", "Ben")  # re-joining starts from zero
    assert led.balances("flat")["Ben"] == D("0.00")


def test_settle_up_moves_balances_and_may_overpay(led):
    led.add_expense("flat", "Asha", "90")
    led.settle_up("flat", "Ben", "Asha", "40")
    assert led.balances("flat") == {"Asha": D("20.00"), "Ben": D("10.00"), "Chen": D("-30.00")}


def test_settle_up_validation(led):
    with pytest.raises(ValueError):
        led.settle_up("flat", "Ben", "Ben", "10")
    with pytest.raises(ValueError):
        led.settle_up("flat", "Ben", "Asha", "0")
    with pytest.raises(ValueError):
        led.settle_up("flat", "Ben", "Dev", "10")  # Dev not a member
    with pytest.raises(TypeError):
        led.settle_up("flat", "Ben", "Asha", 1.5)


def test_suggested_settlements_clear_everything_with_few_payments(led):
    led.add_member("flat", "Dev")
    led.add_expense("flat", "Asha", "1000")
    led.add_expense("flat", "Ben", "333.33", among=["Chen", "Dev"])
    led.add_expense("flat", "Chen", "10", among=["Asha"])
    before = led.balances("flat")
    nonzero = sum(1 for v in before.values() if v != 0)
    plan = led.suggest_settlements("flat")
    assert 0 < len(plan) <= nonzero - 1
    assert all(a > 0 and two_places(a) and p != q for p, q, a in plan)
    apply(led, "flat", plan)
    assert all(v == 0 for v in led.balances("flat").values())


def test_no_settlements_when_all_zero(led):
    assert led.suggest_settlements("flat") == []
    led.add_expense("flat", "Asha", "30")
    apply(led, "flat", led.suggest_settlements("flat"))
    assert led.suggest_settlements("flat") == []


def test_user_balance_across_groups(led):
    led.create_group("trip", ["Asha", "Dev"])
    led.add_expense("flat", "Asha", "90")
    led.add_expense("trip", "Dev", "100")
    assert led.user_balance("Asha") == D("10.00")  # +60 in flat, -50 in trip
    assert led.user_balance("Dev") == D("50.00")
    assert two_places(led.user_balance("Chen"))
