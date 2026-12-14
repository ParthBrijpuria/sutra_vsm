Change of plan: our group is travelling, so expenses now come in more than one currency.

- Every group gets a home currency, set when it is created (default `"INR"`). Every expense may give its own `currency` (ISO code like `"USD"`, `"EUR"`, `"INR"`; default: the group's home currency).
- Add `Ledger.set_rate(currency, home_currency, rate)`: the number of home-currency units for 1 unit of `currency`, as a Decimal-compatible string with up to six decimal places. An expense in a currency with no rate to the group's home currency raises `ValueError`.
- An expense is converted to the home currency once, when it is added, at the rate in force then (round half-up to the paisa/cent). Later rate changes don't change past expenses. The shares are then split exactly as before, in the home currency.
- Balances, settlements and suggestions are in the group's home currency, and the API returns the currency code next to every amount.
- Show the currency in the web UI, and let the user choose it when adding an expense.

Update the API, the UI, and the tests. Existing groups and expenses (created without a currency) must behave exactly as before.
