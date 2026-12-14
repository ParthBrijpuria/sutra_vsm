# Stage 5 progress

- **Step 0:** Stage 4 closed (9577756). The full suite on main: 350 passed, nothing to fix. Plan: `docs/stage5_plan.md`.
- **Step 1:** structural org-graph versions with diff, parent, op, reason and approver; rollback by `restore`. Operation API: pure plans for split, merge, recharter, reassign and adjust_rights. Checkpoints: a non-killing pause at a safe point, saved state, and resume checks for lost files. Events fixed. Tests: `test_restructure_api.py` (3).
- **Step 2:** Unfold and delegate polls read six health signals from unit events. Configured windows and cadence limit duplicate signals.
  Signal events carry their thresholds and evidence sequence numbers.
- **Step 3:** Sonnet diagnoses each unit's signal batch, with a per-unit call limit and local fixes within its rights.
  A recurring signal after local recovery can produce a pure restructure plan for the protocol.
