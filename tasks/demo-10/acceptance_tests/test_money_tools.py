from datetime import date
from decimal import Decimal as D

import pytest

import csvio
import ledger
import reports


# --- ledger ---------------------------------------------------------------------------------
def test_ledger_accounts_splits_and_listing():
    lg = ledger.Ledger()
    lg.add_account("bank", "100")
    with pytest.raises(ValueError):
        lg.add_account("bank")
    a = lg.add(date(2024, 3, 2), "bank", "-30", "food")
    b = lg.add(date(2024, 3, 1), "bank", "-50", None, splits={"rent": "-40", "fees": "-10"})
    assert (a, b) == (1, 2)
    assert lg.balance("bank") == D("20.00")
    rows = lg.transactions(month="2024-03")
    assert [(r["id"], r["category"], r["amount"]) for r in rows] == [(2, "rent", D("-40")), (2, "fees", D("-10")), (1, "food", D("-30"))]
    with pytest.raises(ValueError):
        lg.add(date(2024, 3, 1), "bank", "-5", None, splits={"a": "-2", "b": "-2"})
    with pytest.raises(TypeError):
        lg.add(date(2024, 3, 1), "bank", -1.5, "x")
    with pytest.raises(KeyError):
        lg.add(date(2024, 3, 1), "nope", "-1", "x")


def test_ledger_recurring_clamps_and_is_idempotent():
    lg = ledger.Ledger()
    lg.add_account("bank")
    lg.add_recurring("bank", "-10", "gym", 31, date(2024, 1, 1))
    ids = lg.post_recurring(date(2024, 3, 30))
    assert len(ids) == 2  # 31 Jan, 29 Feb; 31 Mar is after `until`
    assert [r["date"] for r in lg.transactions()] == [date(2024, 1, 31), date(2024, 2, 29)]
    assert lg.post_recurring(date(2024, 3, 30)) == []
    assert len(lg.post_recurring(date(2024, 3, 31))) == 1


def test_ledger_envelopes_carry_only_positive_left():
    lg = ledger.Ledger()
    lg.add_account("bank")
    lg.set_envelope("food", "100")
    lg.add(date(2024, 1, 5), "bank", "-60", "food")
    lg.add(date(2024, 2, 5), "bank", "-170", "food")
    jan, feb, mar = (lg.envelope("food", m) for m in ("2024-01", "2024-02", "2024-03"))
    assert jan == {"allowance": D("100"), "spent": D("60"), "carried": D("0"), "left": D("40")}
    assert feb["carried"] == D("40") and feb["left"] == D("-30")
    assert mar["carried"] == D("0") and mar["left"] == D("100")


def test_ledger_save_load_and_v1_migration(tmp_path):
    lg = ledger.Ledger()
    lg.add_account("bank", "5.25")
    lg.add(date(2024, 3, 1), "bank", "-1.25", "food", note="tea")
    p = tmp_path / "book.json"
    lg.save(p)
    back = ledger.Ledger.load(p)
    assert back.balance("bank") == D("4.00") and back.transactions()[0]["note"] == "tea"
    import json
    data = json.loads(p.read_text())
    assert data["version"] == 2
    data["version"] = 9
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        ledger.Ledger.load(p)


# --- csvio ----------------------------------------------------------------------------------
def test_parse_amount_forms():
    assert csvio.parse_amount("1,234.50") == D("1234.50")
    assert csvio.parse_amount("(45.00)") == D("-45.00")
    assert csvio.parse_amount("$1.00") == D("1.00") and csvio.parse_amount(" 7 ") == D("7.00")
    assert str(csvio.parse_amount("-12.3")) == "-12.30"
    for bad in ("1.234", "abc", ""):
        with pytest.raises(ValueError):
            csvio.parse_amount(bad)


def test_parse_date_ambiguity():
    assert csvio.parse_date("2024-03-04") == date(2024, 3, 4)
    assert csvio.parse_date("25/12/2024") == date(2024, 12, 25)
    assert csvio.parse_date("12/25/2024") == date(2024, 12, 25)
    with pytest.raises(ValueError):
        csvio.parse_date("03/04/2024")
    assert csvio.parse_date("03/04/2024", "%d/%m/%Y") == date(2024, 4, 3)


def test_read_dedupe_write_roundtrip():
    text = "When,Value,Memo\n2024-03-01,(5.00),Coffee  Shop\n2024-03-01,-5.00,coffee shop\nbad,1,x\n2024-03-02,\"1,000.00\",\"Pay, March\"\n"
    rows, errors = csvio.read_bank_csv(text, {"date": "When", "amount": "Value", "description": "Memo"})
    assert [e[0] for e in errors] == [4]
    assert len(rows) == 3
    uniq = csvio.dedupe(rows)
    assert len(uniq) == 2 and uniq[0]["description"] == "Coffee  Shop"
    out = csvio.write_csv(uniq)
    assert out.splitlines()[0] == "date,amount,description"
    back, errs = csvio.read_bank_csv(out, {"date": "date", "amount": "amount", "description": "description"})
    assert errs == [] and back == uniq
    with pytest.raises(KeyError):
        csvio.read_bank_csv(text, {"date": "Nope", "amount": "Value", "description": "Memo"})


# --- reports --------------------------------------------------------------------------------
TX = [
    {"date": "2024-01-03", "amount": "1000", "category": "salary", "payee": "Acme"},
    {"date": "2024-01-04", "amount": "-100", "category": "food", "payee": "Shop"},
    {"date": "2024-02-01", "amount": "-1", "category": "a", "payee": "X"},
    {"date": "2024-02-02", "amount": "-1", "category": "b", "payee": "Y"},
    {"date": "2024-02-03", "amount": "-1", "category": "c", "payee": "Y"},
    {"date": "2024-03-01", "amount": "-150", "category": "food", "payee": "Shop"},
]


def test_monthly_summary_and_mom():
    s = reports.monthly_summary(TX)
    assert s[0] == {"month": "2024-01", "income": D("1000"), "spending": D("100"), "net": D("900")}
    assert [m["month"] for m in s] == ["2024-01", "2024-02", "2024-03"]
    mom = reports.month_over_month(TX)
    assert mom[0] == ("2024-01", D("100"), None)
    assert mom[1][2] == D("-97.0") and mom[2][2] == D("4900.0")


def test_breakdown_percent_sums_to_100():
    rows = reports.category_breakdown(TX, "2024-02")
    assert [r[0] for r in rows] == ["a", "b", "c"]
    assert [r[2] for r in rows] == [34, 33, 33]
    assert reports.category_breakdown(TX, "2023-01") == []


def test_top_payees_and_render_escaping():
    assert reports.top_payees(TX, 2) == [("Shop", D("250")), ("Y", D("2"))]
    rep = {"title": "A<b>", "headers": ["k", "v"], "rows": [["x|y", "1"]]}
    assert "x\\|y" in reports.render(rep, "markdown")
    html = reports.render(rep, "html")
    assert "A&lt;b&gt;" in html and "<table" in html
    assert "x|y" in reports.render(rep, "text")
    with pytest.raises(ValueError):
        reports.render(rep, "pdf")
