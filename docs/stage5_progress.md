# Stage 5 progress

- **Step 0:** Stage 4 closed (9577756). The full suite on main: 350 passed, nothing to fix. Plan: `docs/stage5_plan.md`.
- **Step 1:** structural org-graph versions with diff, parent, op, reason and approver; rollback by `restore`. Operation API: pure plans for split, merge, recharter, reassign and adjust_rights. Checkpoints: a non-killing pause at a safe point, saved state, and resume checks for lost files. Events fixed. Tests: `test_restructure_api.py` (3).
- **Step 4:** Structural plans now transfer live assignments, files, and ledger carves. Splits feed the existing child scheduler. Re-charters check the original goal, and rights changes publish through the functions table.
- **Step 5:** The protocol checks authority and affordability before committing a version at a checkpoint. The next health window can restore the previous structure and preserve checked work. Fake-engine coverage is in `tests/test_protocol.py`.
