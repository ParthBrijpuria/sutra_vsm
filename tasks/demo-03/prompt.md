Feature request: recurring expenses.

Our flat shares rent, internet and a weekly vegetable box. Today someone has to type each of these in every time. Add support for recurring expenses to the `expenses` library.

Add a new module `expenses/recurring.py` with:

1. `RecurringExpense`, a frozen dataclass with fields, in this order: `description`, `paid_by`, `amount`, `split_among` (a tuple of names), `start` (a `datetime.date`), `every` (either `"week"` or `"month"`), and `until` (a `datetime.date` or `None`; default `None`).
   - `amount` follows the same rules as `to_money` in `expenses/money.py` (int, str or Decimal; floats rejected with `TypeError`). Store it as a two-place `Decimal`. It must be greater than zero.
   - Raise `ValueError` if `every` is not `"week"` or `"month"`, if `split_among` is empty, or if `until` is before `start`.

2. `occurrences(recurring, through)`, which returns the list of dates (`datetime.date`) on which the expense happens, from `start` up to and including `through`, and never after `until`.
   - Weekly: `start`, then every 7 days.
   - Monthly: the same day of the month as `start`. If a month is too short, use its last day, but go back to the original day in the next month. For example, a rent starting on 31 January falls on 31 Jan, 28 Feb (29 in a leap year), 31 Mar, 30 Apr, and so on.
   - If `through` is before `start`, return an empty list.

3. `expand(recurring_list, through)`, which turns recurring expenses into ordinary `Expense` objects (from `expenses/models.py`), one per occurrence. Each description is the original description followed by the date in ISO format in brackets, e.g. `"rent (2025-02-28)"`. Order the result by date; on the same date, keep the order of `recurring_list`.

The result of `expand` must work with the existing `compute_balances` unchanged. For example, if Asha pays ₹100 internet shared by Asha, Ben and Chen every month, then after three months Asha is at +199.98 and Ben and Chen are at -99.99 each. Each month follows the existing `split_equally` rounding, so Asha's own share is 33.34.

Please add tests, and keep the existing tests passing.
