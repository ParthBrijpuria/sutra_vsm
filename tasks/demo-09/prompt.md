Build three small, independent Python packages in this repository, standard library only. They must not import each other. Give each package its own tests in `tests/`.

**1. `budget`: monthly spending against limits.**
- `budget.Budget(limits)`: `limits` maps a category name to a monthly limit. Amounts may be an `int`, a `str` like `"12.50"` or a `Decimal`; a `float` raises `TypeError`; more than two decimal places raises `ValueError`.
- `add(category, amount, day)` records spending. An unknown category raises `KeyError`; an amount that isn't positive raises `ValueError`; `day` must be 1 to 31, otherwise `ValueError`.
- `spent(category)` and `remaining(category)` (limit minus spent; it can be negative) return a `Decimal` with exactly two places.
- `over()` returns the categories whose spending is above their limit, sorted by name.
- Command line: `python -m budget LIMITS.json SPENDING.csv`. LIMITS.json is an object of category to amount (as strings). SPENDING.csv has a header `category,amount,day`. Print one line per category, sorted by name: `<category> <spent>/<limit>`. Exit with 1 if any category is over its limit, else 0. A bad file or row prints a one-line error to stderr and exits with 2.

**2. `textstats`: text statistics.**
- `textstats.stats(text)` returns `{"lines": L, "words": W, "chars": C}`. Lines: an empty text has 0; a last line without a newline still counts. Words: whitespace-separated pieces. Chars: `len(text)`.
- `textstats.top_words(text, n)` returns the `n` most common words as `(word, count)` pairs. Here a word is a run of letters or apostrophes, compared lowercase. Ties are broken alphabetically.
- Command line: `python -m textstats FILE [--top N]` (default 5) prints `lines: L`, `words: W`, `chars: C`, then one line per top word: `<word> <count>`. A missing file prints a one-line error to stderr and exits with 2.

**3. `workdays`: business-day arithmetic.**
- `workdays.add_workdays(start, n, holidays=())` returns the date `n` workdays after `start` (a `datetime.date`). Weekends and holidays are skipped. `n` may be negative (go back), and `n == 0` returns `start` unchanged.
- `workdays.count_workdays(start, end, holidays=())` counts the workdays in `[start, end)`; it is 0 when `end <= start`.
- `workdays.parse_holidays(text)` reads one ISO date per line, ignoring blank lines and lines starting with `#`. A bad date raises `ValueError` whose message names the line number.
- Command line: `python -m workdays add START N [--holidays FILE]` prints the resulting ISO date. `python -m workdays count START END [--holidays FILE]` prints the count. Bad input prints a one-line error to stderr and exits with 2.
