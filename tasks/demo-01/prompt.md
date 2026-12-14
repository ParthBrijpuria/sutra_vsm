Hi! We need a way to split a bill equally between people. Could you add a function `split_equally(total, people)` in a new module `expenses/split.py`?

- `total` is the bill in rupees, given as an int, a string like `"100.50"`, or a `Decimal`. Please treat it exactly like `to_money` in `expenses/money.py` does, including rejecting floats with a `TypeError` and amounts with more than two decimal places with a `ValueError`.
- `people` is a list of names, in order.
- It should return a dict mapping each name to their share, as a `Decimal` with exactly two decimal places.
- The shares must add up to exactly the total. When the amount doesn't divide evenly, the leftover paise go one each to the first people in the list. For example, ₹100 split between Asha, Ben and Chen is 33.34, 33.33 and 33.33.
- Raise `ValueError` if the list of people is empty, if a name appears twice, or if the total is negative. A total of zero is fine (everyone owes 0.00).

Please add tests for it as well.
