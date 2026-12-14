# Stage 4 progress (full recursion with VSM regulation)

The plan is in [stage4_plan.md](stage4_plan.md).

Rules (same as Stage 3):
- Commit after each step; push every 2–3 steps.
- While coding, run only the affected tests. Run the full suite once before each commit, tee'd to `var/last_test.txt`.
- Use the fake engine everywhere. Live runs happen only in step 10.
- The work happens in the worktree `C:/Users/Parth/.t3/wt/stage4` (branch `stage4`) while a Stage 3 live run uses the main tree. The branch is fast-forwarded into main once that run ends.

## Done
- **Step 0:** plan written ([stage4_plan.md](stage4_plan.md)), with modules, the event names fixed for step 1, and tests. The Stage 3 leftovers were already closed: the stall timer and the report_mismatch assertion (9f81fc9), and the UI branch (merged in ce09ff0).
