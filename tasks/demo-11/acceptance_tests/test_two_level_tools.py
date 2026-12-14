from datetime import date
from decimal import Decimal as D

import pytest

import importers.bank as bank
import importers.receipts as receipts
import ledger
import reports


# --- ledger ---------------------------------------------------------------------------------
def test_ledger_lists_splits_by_date_and_id():
    book = ledger.Ledger()
    book.add_account("bank", "100")
    book.add_account("cash")
    later = book.add(date(2024, 3, 2), "bank", "-15", "food")
    first = book.add(date(2024, 3, 1), "bank", "-25", None, note="receipt", splits={"food": "-20", "tip": "-5"})
    same_day = book.add(date(2024, 3, 1), "bank", "5", "refund")
    book.add(date(2024, 3, 1), "cash", "5", "refund")
    assert (later, first, same_day) == (1, 2, 3)
    assert str(book.balance("bank")) == "65.00"
    rows = book.transactions(month="2024-03", account="bank")
    assert [(row["id"], row["category"], row["amount"]) for row in rows] == [
        (2, "food", D("-20.00")), (2, "tip", D("-5.00")),
        (3, "refund", D("5.00")), (1, "food", D("-15.00")),
    ]
    assert rows[1] == {
        "id": 2, "date": date(2024, 3, 1), "account": "bank",
        "amount": D("-5.00"), "category": "tip", "note": "receipt",
    }


def test_ledger_monthly_totals_use_original_amounts():
    book = ledger.Ledger()
    book.add_account("bank", "200")
    book.add_account("cash", "5")
    book.add(date(2024, 3, 1), "bank", "-12", None, splits={"food": "-15", "refund": "3"})
    book.add(date(2024, 3, 2), "cash", "20", "repaid")
    book.add(date(2024, 2, 29), "bank", "-4", "food")
    assert book.monthly_totals("2024-03") == {"income": D("20"), "spending": D("12"), "net": D("8")}
    assert book.monthly_totals("2024-03", "bank") == {"income": D("0"), "spending": D("12"), "net": D("-12")}
    assert set(map(str, book.monthly_totals("2024-04").values())) == {"0.00"}


def test_ledger_rejects_bad_amounts_without_mutating_book():
    book = ledger.Ledger()
    book.add_account("bank", "1.50")
    day = date(2024, 3, 1)
    with pytest.raises(ValueError):
        book.add_account("bank", "200")
    with pytest.raises(ValueError):
        book.add(day, "bank", "-5", None, splits={"food": "-4"})
    with pytest.raises(ValueError):
        book.add(day, "bank", "0", None, splits={})
    with pytest.raises(TypeError):
        book.add(day, "bank", "-5", None, splits={"food": -5.0})
    with pytest.raises(KeyError):
        book.add(day, "unknown", "-5", "food")
    assert book.transactions() == [] and book.balance("bank") == D("1.50")
    assert book.add(day, "bank", "-1.50", "food") == 1


def test_ledger_budget_without_rollover_counts_split_spending_only():
    book = ledger.Ledger()
    book.add_account("bank")
    book.set_budget("food", "100", "2024-03")
    book.add(date(2024, 3, 3), "bank", "-30", None, splits={"food": "-25", "tip": "-5"})
    book.add(date(2024, 3, 9), "bank", "10", "food")  # a refund is not spending
    book.add(date(2024, 2, 9), "bank", "-50", "food")
    status = book.budget_status("2024-03")
    assert status == {"food": {"limit": D("100"), "spent": D("25"), "available": D("75")}}
    assert str(status["food"]["available"]) == "75.00"
    assert book.budget_status("2024-02") == {}  # before the budget's start
    assert book.budget_status("2024-04")["food"]["available"] == D("100.00")


def test_ledger_budget_rollover_carries_surplus_and_overspending():
    book = ledger.Ledger()
    book.add_account("bank")
    book.set_budget("fun", "50", "2024-01", rollover=True)
    book.add(date(2024, 1, 5), "bank", "-20", "fun")
    book.add(date(2024, 2, 5), "bank", "-110", "fun")
    assert book.budget_status("2024-01")["fun"]["available"] == D("30.00")
    assert book.budget_status("2024-02")["fun"] == {"limit": D("50"), "spent": D("110"), "available": D("-30")}
    assert book.budget_status("2024-03")["fun"]["available"] == D("20.00")
    assert book.budget_status("2025-01")["fun"]["available"] == D("520.00")


def test_ledger_setting_a_budget_again_replaces_it():
    book = ledger.Ledger()
    book.add_account("bank")
    book.set_budget("fun", "50", "2024-01", rollover=True)
    book.add(date(2024, 1, 5), "bank", "-20", "fun")
    book.set_budget("fun", "40", "2024-02")
    assert book.budget_status("2024-01") == {}
    assert book.budget_status("2024-02")["fun"]["available"] == D("40.00")


def test_ledger_budget_rejects_bad_input():
    book = ledger.Ledger()
    for limit in ("0", "-5", "1.234"):
        with pytest.raises(ValueError):
            book.set_budget("food", limit, "2024-01")
    with pytest.raises(TypeError):
        book.set_budget("food", 5.0, "2024-01")
    for month in ("2024-13", "2024-1", "March"):
        with pytest.raises(ValueError):
            book.set_budget("food", "5", month)
    with pytest.raises(ValueError):
        book.budget_status("2024/01")
    assert book.budget_status("2024-01") == {}


def test_ledger_monthly_recurrence_clamps_and_keeps_its_day():
    book = ledger.Ledger()
    book.add_account("bank")
    rid = book.add_recurring("bank", "-1200", "rent", date(2024, 1, 31), note="flat")
    assert rid == 1
    ids = book.post_recurring(date(2024, 4, 30))
    assert ids == [1, 2, 3, 4]
    rows = book.transactions()
    assert [row["date"] for row in rows] == [date(2024, 1, 31), date(2024, 2, 29), date(2024, 3, 31), date(2024, 4, 30)]
    assert rows[0] == {"id": 1, "date": date(2024, 1, 31), "account": "bank", "amount": D("-1200.00"),
                       "category": "rent", "note": "flat"}
    assert book.balance("bank") == D("-4800.00")


def test_ledger_posting_recurring_twice_does_not_duplicate():
    book = ledger.Ledger()
    book.add_account("bank")
    book.add_recurring("bank", "-10", "gym", date(2024, 1, 1), every="weekly")
    assert book.post_recurring(date(2024, 1, 15)) == [1, 2, 3]
    assert book.post_recurring(date(2024, 1, 15)) == []
    assert book.post_recurring(date(2024, 1, 10)) == []
    book.add(date(2024, 1, 20), "bank", "5", "refund")
    assert book.post_recurring(date(2024, 1, 29)) == [5, 6]
    assert len(book.transactions(month="2024-01")) == 6


def test_ledger_recurring_posts_in_date_then_schedule_order_within_limits():
    book = ledger.Ledger()
    book.add_account("bank")
    weekly = book.add_recurring("bank", "-5", "coffee", date(2024, 3, 1), every="weekly", count=2)
    monthly = book.add_recurring("bank", "100", "salary", date(2024, 2, 8), end=date(2024, 4, 7))
    assert (weekly, monthly) == (1, 2)
    book.post_recurring(date(2024, 12, 31))
    assert [(row["date"], row["category"]) for row in book.transactions()] == [
        (date(2024, 2, 8), "salary"), (date(2024, 3, 1), "coffee"),
        (date(2024, 3, 8), "coffee"), (date(2024, 3, 8), "salary"),
    ]
    rows = book.transactions()
    assert [row["id"] for row in rows] == [1, 2, 3, 4]


def test_ledger_recurring_rejects_bad_schedules_without_changes():
    book = ledger.Ledger()
    book.add_account("bank")
    day = date(2024, 1, 1)
    with pytest.raises(KeyError):
        book.add_recurring("cash", "-5", "x", day)
    with pytest.raises(ValueError):
        book.add_recurring("bank", "-5", "x", day, every="daily")
    with pytest.raises(ValueError):
        book.add_recurring("bank", "-5", "x", day, count=0)
    with pytest.raises(ValueError):
        book.add_recurring("bank", "-5", "x", day, end=date(2023, 12, 31))
    with pytest.raises(ValueError):
        book.add_recurring("bank", "0", "x", day)
    with pytest.raises(TypeError):
        book.add_recurring("bank", -5.0, "x", day)
    assert book.post_recurring(date(2025, 1, 1)) == [] and book.add_recurring("bank", "-5", "x", day) == 1


# --- bank -----------------------------------------------------------------------------------
def test_bank_amount_forms():
    assert str(bank.parse_amount(" 1,234.50 ")) == "1234.50"
    assert str(bank.parse_amount("($12,345.6)")) == "-12345.60"
    assert str(bank.parse_amount("-$7")) == "-7.00"
    assert str(bank.parse_amount("$5000")) == "5000.00"


def test_bank_amount_rejects_bad_syntax_and_float():
    for invalid in ("12,34.50", "1,2345", "(-5.00)", "1.230", "1e2", "", "NaN"):
        with pytest.raises(ValueError):
            bank.parse_amount(invalid)
    with pytest.raises(TypeError):
        bank.parse_amount(1.25)


def test_bank_date_ambiguity_and_explicit_format():
    assert bank.parse_date("2024-02-29") == date(2024, 2, 29)
    assert bank.parse_date("25/03/2024") == date(2024, 3, 25)
    assert bank.parse_date("03/25/2024") == date(2024, 3, 25)
    assert bank.parse_date("03/04/2024", "%d/%m/%Y") == date(2024, 4, 3)
    assert bank.parse_date("03/04/2024", "%m/%d/%Y") == date(2024, 3, 4)
    for invalid in ("03/04/2024", "2023-02-29", "2024-2-09"):
        with pytest.raises(ValueError):
            bank.parse_date(invalid)


def test_bank_maps_headers_and_reports_physical_record_lines():
    text = (
        'Memo,Value,When\n"Coffee,\ntea",(5.0),2024-03-01\n'
        '\nambiguous,1,03/04/2024\nbad amount,12.345,2024-03-02\n'
        'short row,1\nlong row,1,2024-03-01,extra\npay,"1,000",2024-03-03\n'
    )
    mapping = {"date": "When", "amount": "Value", "description": "Memo"}
    rows, errors = bank.read_bank_csv(text, mapping)
    assert rows == [
        {"date": date(2024, 3, 1), "amount": D("-5.00"), "description": "Coffee,\ntea"},
        {"date": date(2024, 3, 3), "amount": D("1000.00"), "description": "pay"},
    ]
    assert errors == [
        (5, "ambiguous date"), (6, "invalid amount"),
        (7, "wrong number of columns"), (8, "wrong number of columns"),
    ]
    rows, errors = bank.read_bank_csv("Memo,Value,When\npaid,1,03/04/2024\n", {**mapping, "date_format": "%d/%m/%Y"})
    assert errors == [] and rows[0]["date"] == date(2024, 4, 3)


def test_bank_bad_header_and_malformed_csv_are_fatal():
    mapping = {"date": "When", "amount": "Value", "description": "Memo"}
    with pytest.raises(KeyError):
        bank.read_bank_csv("When,Amount,Memo\n", mapping)
    with pytest.raises(ValueError):
        bank.read_bank_csv("When,Value,Memo,Memo\n", mapping)
    with pytest.raises(ValueError):
        bank.read_bank_csv('When,Value,Memo\n2024-03-01,5,"unclosed\n', mapping)


def test_bank_dedupes_without_editing_first_description_and_round_trips():
    first = {"date": date(2024, 3, 1), "amount": D("-5.00"), "description": '  Café, "TEA"\nShop  '}
    later = {**first, "description": 'café, "tea" shop'}
    different_amount = {**later, "amount": D("-5.10")}
    different_day = {**later, "date": date(2024, 3, 2)}
    kept = bank.dedupe([first, later, different_amount, different_day])
    assert kept == [first, different_amount, different_day]
    exported = bank.write_csv(kept)
    assert exported.splitlines()[0] == "date,amount,description"
    assert '2024-03-01,-5.00,"  Café, ""TEA""' in exported
    mapping = {name: name for name in ("date", "amount", "description")}
    assert bank.read_bank_csv(exported, mapping) == (kept, [])
    with pytest.raises(TypeError):
        bank.write_csv([{**first, "amount": -5.0}])


# --- receipts -------------------------------------------------------------------------------
def test_receipt_parses_items_and_reconciles_adjustments():
    parsed = receipts.parse_receipt(
        "Tea 2 x 2.25 = 4.50\nBread 1 × $3.00\n"
        "Tax: 0.50\nsubtotal 7.50\nDiscount 1\nTOTAL 7.00\n"
    )
    assert parsed == {
        "items": [
            {"name": "Tea", "quantity": 2, "unit_price": D("2.25"), "amount": D("4.50")},
            {"name": "Bread", "quantity": 1, "unit_price": D("3.00"), "amount": D("3.00")},
        ],
        "subtotal": D("7.50"), "discount": D("1.00"), "tax": D("0.50"), "total": D("7.00"),
    }
    assert str(parsed["discount"]) == "1.00"


def test_receipt_repairs_ocr_only_in_amount_tokens():
    parsed = receipts.parse_receipt(
        "***\n | Oat  Mocha 2X$O.8o = 1.6O *|\n"
        "* TOTAL: 1.6O |\n   |*|\n"
    )
    assert parsed["items"] == [{"name": "Oat  Mocha", "quantity": 2, "unit_price": D("0.80"), "amount": D("1.60")}]
    assert str(parsed["total"]) == "1.60"
    assert str(parsed["discount"]) == str(parsed["tax"]) == "0.00"
    with pytest.raises(ValueError):
        receipts.parse_receipt("Oat O x 1.00\nTOTAL 0.00\n")


def test_receipt_rejects_incorrect_printed_line_and_subtotal():
    for text in (
        "Pens 2 x 1.20 = 2.30\nTOTAL 2.40\n",
        "Pens 2 x 1.20\nSUBTOTAL 2.30\nTOTAL 2.40\n",
    ):
        with pytest.raises(ValueError):
            receipts.parse_receipt(text)


def test_receipt_rejects_total_mismatch_and_excess_discount():
    for text in (
        "Tea 2 x 2.00\nDISCOUNT 0.50\nTAX 0.25\nTOTAL 4.75\n",
        "Tea 1 x 2.00\nDISCOUNT 2.50\nTAX 0.75\nTOTAL 0.25\n",
    ):
        with pytest.raises(ValueError):
            receipts.parse_receipt(text)


def test_receipt_rejects_bad_structure_and_item_tokens():
    for text in (
        "TOTAL 0.00\n",
        "Tea 1 x 2.00\n",
        "Tea 1 x 2.00\nTOTAL 2.00\nTOTAL 2.00\n",
        "Tea 1 x 2.00\nTAX 0.00\nTAX 0.00\nTOTAL 2.00\n",
        "Tea 1 x 2.00\nDISCOUNT 0.00\nBread 1 x 1.00\nTOTAL 3.00\n",
        "Tea 0 x 2.00\nTOTAL 0.00\n",
        "Tea 1 x 2.000\nTOTAL 2.00\n",
    ):
        with pytest.raises(ValueError):
            receipts.parse_receipt(text)


# --- reports --------------------------------------------------------------------------------
TX = [
    {"date": "2024-03-02", "amount": D("-1.00"), "category": "c", "payee": "Shop"},
    {"date": "2024-02-01", "amount": 8, "category": "refund", "payee": "Shop"},
    {"date": "2024-03-01", "amount": "-1", "category": "b", "payee": "Bakery"},
    {"date": "2024-03-05", "amount": "-1.0", "category": "a", "payee": "Shop"},
    {"date": "2024-03-06", "amount": "1", "category": "a", "payee": "Bakery"},
    {"date": "2024-04-01", "amount": "0", "category": "none", "payee": "Shop"},
]


def test_reports_summarise_spending_and_apportion_percentages():
    summary = reports.monthly_summary(TX)
    assert [row["month"] for row in summary] == ["2024-02", "2024-03", "2024-04"]
    assert summary[1] == {"month": "2024-03", "income": D("1"), "spending": D("3"), "net": D("-2")}
    assert str(summary[2]["income"]) == "0.00"
    assert reports.category_breakdown(TX, "2024-03") == [("a", D("1"), 34), ("b", D("1"), 33), ("c", D("1"), 33)]
    unequal = [{**TX[4], "amount": "-3"}, {**TX[2], "amount": "-2"}, TX[0]]
    assert reports.category_breakdown(unequal, "2024-03") == [("a", D("3"), 50), ("b", D("2"), 33), ("c", D("1"), 17)]
    assert reports.category_breakdown(TX, "2024-02") == []


def test_reports_rank_payees_and_reject_float():
    assert reports.top_payees(TX, 2) == [("Shop", D("2")), ("Bakery", D("1"))]
    assert reports.top_payees(TX, 0) == []
    with pytest.raises(ValueError):
        reports.top_payees(TX, -1)
    with pytest.raises(TypeError):
        reports.monthly_summary([{**TX[0], "amount": -1.0}])
