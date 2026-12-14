Build an expense-sharing library from scratch: a Python package named `sharing` (standard library only) that friends can use to track shared costs in groups and settle up.

The public API is a single class, `sharing.Ledger` (importable as `from sharing import Ledger`). All money is in rupees, returned as `Decimal` with exactly two decimal places.

**Money input.** Wherever an amount is accepted, it may be an `int`, a `str` like `"99.50"`, or a `Decimal`. It must have at most two decimal places. A `float` (or `bool`) must raise `TypeError`. Anything else that isn't a valid amount raises `ValueError`.

**Users and groups**
- `add_user(name)`: register a user. A duplicate name raises `ValueError`.
- `create_group(group, members)`: create a group with a list of existing users. The list may be empty. Raise `ValueError` for a duplicate group name, an unknown user, or a name listed twice.
- `add_member(group, user)`: add an existing user to a group. Raise `ValueError` if they are already a member.
- `remove_member(group, user)`: a member leaves. Allowed only when their balance in that group is exactly 0.00; otherwise raise `ValueError`. Their past expenses and payments stay in the history.
- `members(group)` returns the current members in the order they joined.
- Any unknown group or user raises `KeyError`.

**Expenses:** `add_expense(group, paid_by, amount, split="equal", among=None, shares=None)`.
- The payer must be a current member. `amount` must be greater than zero.
- `split="equal"`: shared by `among`, a list of current members; if `among` is `None`, use all current members. Each person's share is the amount divided equally to the paisa. Leftover paise go one each to the first people in `among`, so ₹100 among A, B, C is 33.34, 33.33, 33.33.
- `split="exact"`: `shares` maps members to amounts that must add up to exactly `amount`.
- `split="percent"`: `shares` maps members to percentages (int, str or Decimal; up to two decimal places) that must add up to exactly 100. Each share is rounded down to the paisa, and the leftover paise go one each to members in the order they appear in `shares`.
- Raise `ValueError` for an unknown split type, a share for someone who isn't a current member, totals that don't match, negative shares, an empty `among`, or an equal split in a group with no members.
- Returns an expense id (an `int`, unique within the ledger).

**Balances and settling up**
- `balances(group)` returns `{member: Decimal}` for current members. Positive means the group owes them; negative means they owe. The balances of a group always add up to exactly 0.00 (members who left have 0.00). An empty group returns `{}`.
- `settle_up(group, payer, payee, amount)`: record that `payer` paid `payee` this amount directly. The payer's balance goes up by the amount and the payee's goes down. Both must be current members and different people, and the amount must be greater than zero. Overpaying is allowed and simply flips the sign.
- `suggest_settlements(group)` returns a list of `(payer, payee, amount)` tuples that would bring every balance in the group to zero, using at most (number of members with a non-zero balance − 1) payments. All amounts must be greater than zero. If everyone is at zero, return `[]`.
- `user_balance(user)` returns the user's net balance across all groups.

Write tests as you go.
