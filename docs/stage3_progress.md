# Stage 3 progress (one level of unfolding)

The plan is in [stage3_plan.md](stage3_plan.md).

Rules (same as Stage 2):
- Commit after each step; push every 2–3 steps.
- While coding, run only the affected tests. Run the full suite once before each commit, tee'd to `var/last_test.txt`.
- Fake engine everywhere. Live runs only in step 9: one small no-split demo and one larger unfold demo.

## Done
- **Step 0:** plan written. The Stage 2 open issues, and why each waits:
  - `need_help` in delegate mode still fails the task (cause missing_context) and doesn't pause it. A pause would have to stop sibling tasks halfway and resume them later. That isn't cheap, and in Stage 3 the parent already handles a failed child.
  - A rejected interface proposal re-runs the task fresh with a note. That's fine.
  - Parallel Codex workers share one CODEX_HOME. Claude stays the default.
  - The escape watch's reach is unchanged. Stage 3 reuses it for children (see step 1).

## Next
- Step 1: org graph, child units, event names.

## Open issues
- (none yet)
