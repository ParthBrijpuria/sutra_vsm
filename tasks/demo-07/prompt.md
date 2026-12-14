Build `shelf`, a command-line reading tracker, as a Python package run with `python -m shelf` (standard library only). Data lives in a JSON file whose path comes from the `--db` option (default `shelf.json` in the current folder). If the file doesn't exist yet, treat it as empty.

Commands:
- `add "<title>" --author "<author>" [--pages N]`: add a book with status `want`. Print its id: a short number, unique and never reused.
- `start <id> [--date YYYY-MM-DD]`: set the status to `reading` and record the start date (default: today).
- `progress <id> <page>`: record the current page. It can't go above `--pages` (when known) or backwards.
- `finish <id> [--date YYYY-MM-DD] [--rating 1-5]`: set the status to `done`, record the finish date, and set the current page to the total if it is known.
- `abandon <id>`: set the status to `dropped`.
- `list [--status want|reading|done|dropped] [--author TEXT]`: print a table with id, title, author, status and progress (`120/300` or `120/?`). The author filter is a case-insensitive substring match.
- `stats [--year YYYY]`: books finished (in that year, if given), pages read in finished books, average rating (ignoring unrated books), and the average number of days from start to finish.

Rules: dates are ISO dates; a finish date can't be before the start date. Errors (unknown id, bad date, an invalid status change such as finishing a book you never started) print a one-line message to stderr and exit with status 2. Everything else exits with 0. Never crash with a traceback on bad input.

Write the core logic so it can be tested without the command line, and add tests for it and for the command line.
