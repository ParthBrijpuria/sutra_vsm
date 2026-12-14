# Stage 5 progress

- **Step 0:** Stage 4 closed (9577756). The full suite on main: 350 passed, nothing to fix. Plan: `docs/stage5_plan.md`.
- **Step 1:** structural org-graph versions with diff, parent, op, reason and approver; rollback by `restore`. Operation API: pure plans for split, merge, recharter, reassign and adjust_rights. Checkpoints: a non-killing pause at a safe point, saved state, and resume checks for lost files. Events fixed. Tests: `test_restructure_api.py` (3).
- **Step 6:** Register `oscillation.check` for validation. Call `oscillation.record(ctx, plan, time.time())` before logging each `restructure_applied` with its plan, so a resumed run can restore the limits.
  The load meter includes diagnosis and restructuring in management spend and reports them in a separate bucket.
- **Step 7:** Register `decide.check` to validate affordability, checkpoint readiness, functions-table authority, and charter changes. Use the `by` field from `decide.decide` for protocol submission.
  Decisions log their deciding rule. Goal changes and loosened constraints queue a question for the human.
