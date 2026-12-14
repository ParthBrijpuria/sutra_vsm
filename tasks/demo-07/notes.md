# demo-07: reading-tracker CLI (medium, unrelated domain)

A deliberately unrelated domain, so later stages can't lean on knowledge carried over from
the expense tasks. Medium-sized: a small state machine (want → reading → done/dropped),
persistence, a CLI surface with exit codes, and some date arithmetic in `stats`.

**Acceptance tests: TODO.** Planned: drive `python -m shelf --db <tmp>` via subprocess,
covering ids never reused after delete-free history, status-transition errors (exit 2,
no traceback), progress bounds, the stats averages (unrated books ignored, year filter),
and a missing db file treated as empty.
