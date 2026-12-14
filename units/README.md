# units/

**Stage 1** has exactly one unit per run, and its code lives in the kernel: `kernel/unit.py` (the record),
`kernel/unit_runner.py` (charter -> work -> audit -> rework -> report), `kernel/charter.py`, `kernel/audit.py`,
`kernel/ledger.py`, `kernel/guard.py`, `kernel/report.py`. One unit doesn't need a package of its own.

This folder is for **Stage 2+**, when there are several units (and, from Stage 3, units nested inside units,
using the `parent_unit_id` every event already carries).
