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
- **Step 9 (fake):** `tests/test_stage5_scenarios.py` drives four whole fake runs, and all pass: 1 growing unit split mid-run, 2 a manager with nothing to decide merged into its parent, 3 rights narrowed after a report mismatch, 4 a worsening split rolled back and the run finishes. Kernel bugs they found, all fixed:
  - the org graph aliased a child's slice list;
  - the hollow-test check ignored inherited work;
  - the persistence rule missed a `task_started` attempt;
  - a merge moved done tasks;
  - a merge refused only because the unit was busy now waits for it to be idle and retries (expires after max(2 windows, 60 s));
  - a protocol recharter tripped the charter.json watch;
  - a fixed-time sample judged a split before its new units had worked. Now a split is measured once each new unit has finished or been audited enough (capped at 4 windows), which made scenario 4 independent of machine load.
- **Audit 2026-12-15:** B1–B3, S1–S3 and S5–S8 were merged and confirmed fixed in the re-check. Also done: S6, M3, M1 (`stage` on restructure_checked; a cooldown refusal asks no human), M4 (a merge queues the merged child's checks as a parent fix), and few_decisions never fires on the root. In progress (one subagent): M5, the S4 version/affirmative gap, the M2 residual, and S7 pytest outside merge_lock. No live step 9 run until these are merged to main.
