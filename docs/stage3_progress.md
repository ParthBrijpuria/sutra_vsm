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

- **Steps 5–7** (one commit: they share `Unfolding` in `kernel/org.py`).
  - **Step 5, contracts** (`kernel/contracts.py`):
    - Child charters: code fills the structure (done checks, owned paths plus `tests/<cid>/`, budget, decision rights, the registry contracts it provides/uses); one contract_writer call writes only the wording. `ground()` ties every item to the parent charter, or the build raises.
    - Registry: one parent call before any child builds. Code checks that every cross-child link has an interface (dependency: provider → user), with one repair. Written to `interfaces/registry.json` (versioned, a kernel file under the parent's escape watch).
    - Children get a read-only copy; editing it trips the slice check.
    - Proposals: a child's task worker that needs a registry change escalates (`Delegation._decide_interface` → `ctx.escalate` → `Unfolding.propose`). Code refuses non-parties with no call; otherwise one parent call decides. On accept: version bump, `registry_version`, `interface_notified` to the siblings involved, who are flagged for re-check (their spot check runs on the merged result).
  - **Step 6, children** (`Unfolding.run`):
    - Children run in parallel under a run-wide worker semaphore (`max_workers_total` 4). The parent keeps `parent_reserve` (25%); the rest is split evenly and carved.
    - Each finished child is merged under the merge lock and the parent's escape watch (`skip=children/`), and gets a `child_report`.
    - The commitments tracker polls every 2 s (`commitment_sample`: progress vs spend). Drift (≥ 60% spent and spend − progress ≥ 0.4) triggers at most one `renegotiation` per child: extend from the parent's free money, else move from the sibling with the most left; `Ledger.grow` / `grow_budget` keep the totals equal.
    - A failed child is retried once, narrowed (one worker, the failure as a note, a fresh carve). Then the parent cancels and fails, naming it. Usage, auth, guard and cancel stops are never retried.
  - **Step 7, integration:**
    - Spot checks re-run each child's own test files on a fresh copy of the merged result. A mismatch logs `report_mismatch` kind=spot_check and sets the child's trust to low.
    - The parent's whole-result audit routes each failure to the owning child (named file → owned path, else the done check's child, else the biggest child), as a fix run: ≤ `integration_rounds` (2), with `integration_round.fix_units`.
    - The report gains `structure`: children, registry, renegotiations, and `loadmeter.org_load` (tokens per unit, management:work ratio, the root's max context next to the projected delegate context). `budget_returned` now uses the child's final budget, so extensions count.
  - Tests: `tests/test_unfold.py` (14). They cover:
    - a full unfold;
    - retry bounded / retry succeeds;
    - proposal flow and notification;
    - one renegotiation and budget moves conserving the total;
    - a missing interface caught;
    - an ungrounded child charter rejected;
    - a sibling-slice write blocked (no merge, no retry);
    - an escape into the parent's work caught;
    - spot-check mismatch → low trust;
    - an integration fix routed to the owner;
    - fix-target routing;
    - a whole `run_unit` with `structure` in the report.
  - Suite: default run 225 passed in 37 s; full run (`-m "slow or not slow"`) 270 passed in 107 s. Five unfold tests are marked slow; the full run is over 90 s because of them and the Stage 2 delegate tests.
  - Bug found while testing: a retry spec wasn't stored, so the retry bound never applied (an endless loop). Fixed.

- **Step 8:** UI by the design subagent (Codex gpt-6.3-astra), built against `ui/web/src/fixtures/stage3_unfold_run.json` (a fake-engine unfold run).
  - Run → Unit for an unfold run shows: Organization (a React Flow tree, child cards with budget/trust/attempts, interface edges, inspectors), Decision (candidates, rules, hard limits, terms, reason), Activities (with driver labels and coupling), Registry (signatures, history, proposals, notified), and Oversight (progress-vs-spend charts, renegotiations, spot checks, integration fixes, load).
  - Custom timeline rows for the 15 Stage 3 events.
  - I verified it: `npm run build` passes; vitest 29/29, including the new `unfold.test.tsx`. Screenshots wait for the live unfold run (step 9).
  - Contract findings from the subagent:
    - The root's status in the org graph went stale. Fixed: it is now set at the end.
    - Per-attempt overspend isn't visible in the child totals; the UI reads `budget_returned` for it.
    - Retry attempts reuse audit round numbers (they are per attempt).

## Next
- Step 9: live demos (demo-02 auto, demo-06 unfold), then the report.

## Open issues
- Re-check of notified siblings is the end-of-run spot check, not a mid-run re-queue of their tasks.
- Commitment progress is coarse for an execute child (0/1 until done), so drift there means "spent most and not finished".
