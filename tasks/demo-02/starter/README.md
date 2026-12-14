# expenses

A small library for sharing expenses among friends. Amounts are in rupees and kept as
`Decimal` with two decimal places (see `expenses/money.py`).

Run the tests with `python -m pytest`.

Modules: `money` (parsing/formatting), `split` (equal splits to the paisa),
`models` (`Expense`), `balances` (net balance per member).
