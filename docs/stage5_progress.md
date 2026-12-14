# Stage 5 progress

- **Step 0:** Stage 4 closed (9577756). The full suite on main: 350 passed, nothing to fix. Plan: `docs/stage5_plan.md`.
- **Step 1:** structural org-graph versions with diff, parent, op, reason and approver; rollback by `restore`. Operation API: pure plans for split, merge, recharter, reassign and adjust_rights. Checkpoints: a non-killing pause at a safe point, saved state, and resume checks for lost files. Events fixed. Tests: `test_restructure_api.py` (3).
- **Fold-ins:**
  - nested slice bug (a unit's own `tests/<cid>/` folder no longer glues or clashes its candidate children; a shared test file still does);
  - M3 (an unfolding unit's TASCOI actors = its child ids);
  - speed: the planner call starts alongside the activity model with a bounded money/turn share; it is used only if delegate is chosen, and the decision uses the budget from before.
  - Plans carry an `id` (UI contract gap).
- **Step 6:** Register `oscillation.check` for validation. Call `oscillation.record(ctx, plan, time.time())` before logging each `restructure_applied` with its plan, so a resumed run can restore the limits.
  The load meter includes diagnosis and restructuring in management spend and reports them in a separate bucket.
- **Step 7:** Register `decide.check` to validate affordability, checkpoint readiness, functions-table authority, and charter changes. Use the `by` field from `decide.decide` for protocol submission.
  Decisions log their deciding rule. Goal changes and loosened constraints queue a question for the human.
- **Step 2:** Unfold and delegate polls read six health signals from unit events. Configured windows and cadence limit duplicate signals.
  Signal events carry their thresholds and evidence sequence numbers.
- **Step 3:** Sonnet diagnoses each unit's signal batch, with a per-unit call limit and local fixes within its rights.
  A recurring signal after local recovery can produce a pure restructure plan for the protocol.
- **Step 4:** Structural plans now transfer live assignments, files, and ledger carves. Splits feed the existing child scheduler. Re-charters check the original goal, and rights changes publish through the functions table.
- **Step 5:** The protocol checks authority and affordability before committing a version at a checkpoint. The next health window can restore the previous structure and preserve checked work. Fake-engine coverage is in `tests/test_protocol.py`.
- **Step 9 (fake), in progress:** `tests/test_stage5_scenarios.py` drives whole fake runs. Scenario 1 (a growing unit is split mid-run) and scenario 3 (rights narrowed) pass end to end. They found two kernel bugs, both fixed:
  - the org graph aliased a child's slice list;
  - the hollow-test check ignored inherited work.
  Scenarios 2 and 4 are skipped until audit B2/M4 land.
- **Audit 2026-12-15 (not done):** four parallel branches are working on the findings:
  - B1+S5+M2;
  - B2+B3+S8;
  - S2+S3+S4+S7;
  - UI S1.
  Done here: S6 (rollback from real health events; narrowed right blocks a proposal) and M3. M1/M4/M5 come after the merges. No live step 9 run until B1–B3 are merged.
