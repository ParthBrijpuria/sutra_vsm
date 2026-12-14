# Stage 5 progress

- **Step 0:** Stage 4 closed (9577756). The full suite on main: 350 passed, nothing to fix. Plan: `docs/stage5_plan.md`.
- **Step 1:** structural org-graph versions with diff, parent, op, reason and approver; rollback by `restore`. Operation API: pure plans for split, merge, recharter, reassign and adjust_rights. Checkpoints: a non-killing pause at a safe point, saved state, and resume checks for lost files. Events fixed. Tests: `test_restructure_api.py` (3).
- **Fold-ins:**
  - nested slice bug (a unit's own `tests/<cid>/` folder no longer glues or clashes its candidate children; a shared test file still does);
  - M3 (an unfolding unit's TASCOI actors = its child ids);
  - speed: the planner call starts alongside the activity model with a bounded money/turn share; it is used only if delegate is chosen, and the decision uses the budget from before.
  - Plans carry an `id` (UI contract gap).
