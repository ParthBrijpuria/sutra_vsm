# demo-03: add recurring expenses to the existing app (medium)

A feature in an existing codebase: the agent has to read `money`, `split`, `models` and
`balances` and reuse them (amount validation, paisa rounding) rather than re-invent them.
The calendar edge cases are the point: month-end clamping that must *not* drift
(31 Jan → 28 Feb → 31 Mar), leap years, an `until` bound, and `through` before `start`.
The acceptance tests check behaviour only (no file layout beyond the module and names in
the prompt). Reference solution: tests/reference/demo-03/.
