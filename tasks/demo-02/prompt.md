Bug report: balances are wrong when the person who paid is also one of the people sharing the cost.

Example: Asha paid ₹90 for a dinner shared by Asha, Ben and Chen. Ben and Chen should each owe ₹30, so Asha should be owed ₹60. But `compute_balances` shows Asha at ₹0.00.

A second problem shows up with ₹100 split three ways: we get balances like `-33.33333333333333333333333333`, and they don't add up to zero.

Expected behaviour of `compute_balances` in `expenses/balances.py`:
- Each balance is in rupees with exactly two decimal places.
- Across the group, the balances always add up to exactly zero.
- Each expense is shared using the same rule as `split_equally` in `expenses/split.py`: leftover paise go one each to the first people in `split_among`. So if Asha pays ₹100 shared by Asha, Ben and Chen, then Asha's share is 33.34 and she is owed 66.66, while Ben and Chen are at -33.33 each.
- Members with no expenses, for example someone who has left the group, still appear with 0.00.

Please fix it and add a regression test.
