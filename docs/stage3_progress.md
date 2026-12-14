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

- **Step 1:** plumbing.
  - `kernel/orggraph.py`: a versioned `orggraph.json` with an `orggraph_version` callback.
  - `kernel/child.py` `run_child`:
    - the budget is carved from the parent ledger (a reservation); the child's own ledger enforces it, and unspent money returns at settle;
    - the child runs in its own sandbox, started from the parent's work;
    - its slice is enforced as Edit rules on its lone worker, plus an ownership diff at the end (the registry counts as outside the slice);
    - a depth guard (MAX_DEPTH 1; asking for unfold → `guard_blocked` kind=depth);
    - a shared cancel flag (`UnitStatus.cancelled`), a shared usage gate and a run-wide worker semaphore.
  - `EventLog.for_unit` (child events carry unit_id and parent_unit_id).
  - `after_charter()` is split out of `_drive`, so root and children share it.
  - `fold_unit` folds one unit, plus `children` and `org` (the UI contract, documented in `fold_org`).
  - All Stage 3 event names are fixed in `log/events.py`.
  - Tests: `tests/test_child.py` (8).
  - Fixed a timing-dependent usage-limit test. Full suite: 235 passed in 86 s.

- **Step 2:** `kernel/activities.py`.
  - The model: id, name, outputs, done_checks, depends_on, skills, touches, services, uncertainty, source_trace.
  - Code validation: ids, deps, acyclic, every done check covered, traced to the goal (the charter's grounding), path sanity.
  - One repair that resumes the session, then a clear failure.
  - Writes `activities.json`; events `activities_proposed` / `activities_accepted`.
  - New roles: activity_modeller and contract_writer (Sonnet), driver_labeller (Haiku), parent (Sonnet); role files are in `roles/`.
  - Tests: `tests/test_activities.py` (9). Root-context fixture in `tests/stage3_fakes.py`.
  - Full suite: 245 passed in 58 s.

- **Step 3:** `kernel/drivers.py`.
  - Code computes environment (top folder + services; test folders don't count) and coupling (dependency, shared-file and shared-service links).
  - One Haiku call labels technology, customer, time and decision load against fixed lists; any label off the list falls back to a code default, recorded per label.
  - Writes `drivers.json`; event `drivers_set`.
  - Tests: `tests/test_drivers.py` (3).
- **Step 4:** the unfold evaluator (`kernel/mode.py` `evaluate` / `pick`, `kernel/org.py` `decide_structure`).
  - Candidates: execute, delegate, and 1–2 code groupings (by area/shared files; then by technology). More than 4 groups are merged by links.
  - Rules: per-child S1 (done checks, disjoint paths, decision load ≥ med, sibling links), coupling ratio, the load threshold, hard limits (max children, min budget per child, strictly smaller).
  - Net benefit: every term is logged.
  - Ties go to the simpler structure. A forced mode never waives a rule.
  - Calibration lives in engines.yaml `unfold:` and comes from Stage 2 runs 2de459f0 and 1623e7fc. Both had 3 tasks, so the per-task slope is an assumption, stated there.
  - `--mode unfold` in the CLI and API.
  - Small jobs and forced modes log `unfold_decision` without model calls.
  - Tests: `tests/test_evaluator.py` (7) plus 2 run-level tests.
  - One full suite run covered steps 3 and 4: 256 passed in 41 s.

## Next
- Step 5: contract writer and contract-first registry.

## Open issues
- (none yet)
