Build three independent Python packages for personal money tracking, standard library only. They must not import each other; they only exchange plain data (dicts, JSON, CSV). Give each package its own tests in `tests/` (`tests/test_ledger.py`, `tests/test_csvio.py`, `tests/test_reports.py`). Money is always `decimal.Decimal` with two places; a `float` amount anywhere raises `TypeError`.

## 1. `ledger`: the expense app core

- `ledger.Ledger()`: an in-memory book.
- `add_account(name, opening="0")` adds an account. A duplicate name raises `ValueError`. `balance(name)` returns its balance.
- `add(date, account, amount, category, note="", splits=None)` records a transaction and returns its integer id (1, 2, …). The amount is negative for spending. `splits`, if given, maps category names to amounts. The splits must sum exactly to `amount`, otherwise `ValueError`; with splits, `category` is ignored and may be `None`. An unknown account raises `KeyError`.
- `transactions(month=None, account=None)` returns dicts `{"id", "date", "account", "amount", "category", "note"}` in date order, then id order. A split transaction appears once per split, with that split's category and amount. `month` is `"YYYY-MM"`.
- **Recurring rules:** `add_recurring(account, amount, category, day, start, end=None)` adds a monthly transaction on `day`. If the month is shorter, it falls on that month's last day (a rule for the 31st falls on 29 Feb 2024). `post_recurring(until)` posts every occurrence from `start` up to and including `until` that isn't posted yet. Calling it twice posts nothing new. It returns the new ids.
- **Envelopes:** `set_envelope(category, monthly)` sets a monthly spending allowance. `envelope(category, month)` returns `{"allowance", "spent", "carried", "left"}`. `spent` is the positive total spending in that month. `carried` is the previous month's `left`, but never below 0; the first month with an envelope carries 0. `left = allowance + carried - spent`.
- **Persistence:** `save(path)` writes JSON `{"version": 2, ...}`. `Ledger.load(path)` reads version 2. It also reads version 1 files, which have no `"version"` key and store amounts as integer cents. Any other version raises `ValueError`.

## 2. `csvio`: bank CSV import/export (library + CLI)

- `csvio.parse_amount(text)` accepts `"1,234.50"`, `"-12.3"`, `"(45.00)"` (parentheses mean negative), `"$1.00"` and `" 7 "`. It returns a `Decimal` with two places. Anything else, including more than two decimal places, raises `ValueError`.
- `csvio.parse_date(text, fmt=None)` tries `%Y-%m-%d`, `%d/%m/%Y` and `%m/%d/%Y` in that order when `fmt` is None. It returns a `datetime.date`. A text matching both day-first and month-first formats (like `03/04/2024`) is ambiguous: raise `ValueError`, unless `fmt` is given.
- `csvio.read_bank_csv(text, mapping)`: `mapping` is a dict with keys `date`, `amount` and `description`, which name CSV columns, and optional `date_format`. It returns `(rows, errors)`. `rows` are dicts `{"date": date, "amount": Decimal, "description": str}`. `errors` are `(line_number, message)` for bad rows (the header is line 1); bad rows are skipped, not fatal. A missing mapped column raises `KeyError`.
- `csvio.dedupe(rows)` drops later duplicates. Two rows are duplicates if they have the same date and amount, and their descriptions match after lowercasing and collapsing whitespace. It keeps the first and preserves order.
- `csvio.write_csv(rows)` returns CSV text with the header `date,amount,description`. Dates are ISO, amounts have two places, and fields with commas or quotes are quoted the standard way. Reading the output back with the identity mapping gives the same rows.
- CLI: `python -m csvio import BANK.csv --mapping MAP.json [--out OUT.csv]` prints `imported N, skipped M, duplicates D`, and each error as `line L: message` on stderr. It exits 1 if any row was skipped, else 0. `python -m csvio validate BANK.csv --mapping MAP.json` only reports. Bad arguments or files exit 2.

## 3. `reports`: report generator (library + CLI)

Input is a list of dicts `{"date": "YYYY-MM-DD", "amount": "-12.50", "category": str, "payee": str}` (amounts as strings).
- `reports.monthly_summary(txns)` returns a list of `{"month", "income", "spending", "net"}` sorted by month. Income is the sum of positive amounts; spending is the positive sum of negative amounts; `net = income - spending`. All are Decimals.
- `reports.category_breakdown(txns, month)` returns `[(category, spent, percent)]` for spending only, sorted by spent descending, then name. `percent` values are integers that sum to exactly 100 when there is any spending: use largest-remainder rounding, with ties going to the earlier row in that order. No spending → `[]`.
- `reports.month_over_month(txns)` returns `[(month, spending, change_percent)]`. `change_percent` is `None` for the first month or when the previous spending was 0; otherwise it is rounded half-up to one decimal place, as a Decimal.
- `reports.top_payees(txns, n)` returns the `n` biggest payees by spending as `(payee, spent)`. Ties are broken by name.
- `reports.render(report, fmt)`: `report` is `{"title": str, "rows": [[...]], "headers": [...]}`. `fmt` is `"text"` (aligned columns, numbers right-aligned), `"markdown"` (a pipe table, with `|` in cells escaped as `\|`) or `"html"` (a `<table>`, with every cell and the title HTML-escaped). An unknown format raises `ValueError`.
- CLI: `python -m reports TXNS.json --month YYYY-MM [--format text|markdown|html]` prints the category breakdown for that month. A bad file exits 2.
