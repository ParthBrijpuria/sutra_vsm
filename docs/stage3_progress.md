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

- **Step 9, first live pass (before the audit fixes; it doesn't count as evidence):**
  - demo-02 (auto): execute, no split, no activity-model call. Hidden tests 8/8, $0.27. Run 02558906.
  - demo-06 (`--mode unfold`): the evaluator rejected every unfold candidate and ran delegate, which failed its integration audit after 2 rounds ($1.36, run 0216b9f7).
    - Why it couldn't split: the 2-child grouping made a child of the tests-only activity, which fails S1 "decisions of its own". A README shared by the ledger and web activities merged the rest into one group.
    - The modeller also read demo-06's change request (multi-currency) into the activities.

- **Audit fixes (independent static review of steps 0–8, up to 7960277).** Developed in a worktree while the live run finished.
  - **B1, sibling sandbox writes:**
    - A child's lone worker now runs in a workspace copy (`ws`). The kernel copies the worker's own changes back into the child's work folder, which an EscapeWatch (`ctx.box_watch`) holds to a manifest.
    - The box is checked before and after each work call, before each copy-back and at the end. Any other write (a sibling's code included) is `guard_blocked` kind=escape and is never merged or retried.
    - A delegating child checks its box, then hands over to its Delegation's own watch.
    - Test: the c1 worker writes into c2's real box path while c2's call runs → caught, nothing of c2 merged, decision `fail`.
    - Remaining reach: a write into a sibling's *workspace* copy during that sibling's own call can't be told apart from the sibling's work. That is the same reach as Stage 2's task workspaces; the OS sandbox is the real fix.
  - **B2, hard limits are kernel checks:** `child.limit_problems` runs in `run_child` before any carve. Each breach is `guard_blocked` kind=limits:
    - done checks not a proper, non-empty part of the parent's;
    - a source trace not grounded in the parent's goal, or the traces together covering more than 90% of the goal's words (a one-character change no longer passes);
    - usd below `min_child_usd`;
    - `max_children` already running;
    - a slice that includes the registry.
    - Unfold also re-checks the minimum after the contract calls, before any carve.
    - One test each, plus a valid child passing.
  - **S1, spot checks:** they rerun each done child's charter done checks on the merged result with the Stage 2 runner (`audit.done_check_status`, hollow detection), with one pytest run for all children. They compare with the child's own report: if the merged result fails, or the report doesn't show its done checks passing, that is `report_mismatch` and low trust. They repeat for fix runs after each round. Test: a hollow test on the merged result is caught.
  - **S2, registry push:** an accepted change writes the new registry into each running affected sibling's box. The kernel write is recorded in its watches and start files, and a note is queued for its next call. Notified siblings are marked for re-check (their spot check). Test with a live sibling.
  - **S3, cross-cutting fixes:** a failure naming files no child owns goes to the parent's own execute worker, with Edit rules for exactly those paths. It works in a copy; the kernel copies back only those paths, under the parent's watch (`parent_fix`). Only a failure with nothing to go on still goes to the biggest child.
  - **S4, overshoot:** `budget_returned` now carries `over_usd`, and `returned` is never negative. An overshoot logs `over_carve` and is charged to the parent's reserve. If that leaves the parent below zero, `stop_all` cancels every unit and kills their running processes. Tests: a moderate overshoot is paid from the reserve with spent ≤ budget; a large one stops everything and no call starts afterwards. Every unfold test now asserts nothing is held and spent ≤ budget.
  - **S5, failure rule (code):**
    - Usage, auth, cancel and guard stops fail at once.
    - The first failure is retried, narrowed to the failing done checks. The retry starts from the failed attempt's owned files, and its carve is capped at the first share.
    - A second failure is absorbed by the parent's own worker when it is ≤ `absorb_max_checks` (1) done checks and money is left; otherwise it fails.
    - Each choice is logged as `child_decision`. Tests for retry→fail and retry→absorb.
  - **S6, renegotiation:** a stall (nothing moved for `stall_s`, default 600 s) triggers it too. `trim` drops the named done checks from the running child's charter, which its live audit reads. It notes the child and logs the drop, and the parent owns those checks at integration (fixes route to the parent worker). Test.
  - **Minor:**
    - registry paths are refused in slices (B2);
    - `stop_all` kills live children's processes (`LocalExecutor.kill_all`, tested with a real sleeping process);
    - execute-mode children can propose interface changes (worker status `need_change` with a proposal; once per unit; tested).
  - **Also, from the live run:** a tests-only activity now joins the group of what it tests, instead of becoming a child (test added).
  - Tests: `tests/test_unfold_audit.py` (17) and the updated `test_unfold.py` and `test_child.py`.
  - Suite, from the main tree: the default run (fast subset) passes 241 in 25 s; the full run (`-m "slow or not slow"`) passes 289 in 69 s. Spot checks run pytest once for all children. Seven unfold tests are marked slow.

- **Step 9, second pass (after the audit fixes):**
  - demo-02 auto: execute, no split, 8/8 hidden tests, $0.099 (run f1228813).
  - demo-05 `--mode unfold`: the rules refused the split. "unfold 3 (by area)" failed: the README-only child had no decisions of its own, and coupling was 3/7 = 0.43 > 0.34. It fell back to delegate, which finished after one fix round, $0.70 (run c2f0686d). Refusing was correct; the thresholds are unchanged.
  - A driver bug found there: a doc file (root `*.md`, `docs/`) counted as an area. Docs are now no area, like tests, so a doc-only activity joins what it documents (commit 1bd1083).
- **Re-check items:**
  - (a) Stall: `last_progress[cid]` moves only when a child's done count changes, and a stall fires after `stall_s` without progress whatever the spend. Test: rising spend with flat progress is flagged.
  - (b) The hollow-test spot check asserts a `report_mismatch` event for `.c2`.
  - (c) Child boxes are `children/<cid>-<n>-<random hex>`, so a sibling's path can't be guessed. The real fix is per-child OS isolation (noted in the report).
- **demo-09** (new): three independent stdlib packages (`budget`, `textstats`, `workdays`), each with a library, a command line and its own tests, sharing nothing. It is for an honest auto-mode unfold run; demo-05/06 are one coupled system. Hidden tests were checked against a scratch reference implementation (8/8).

- **demo-09 auto, live (run 277dff1f, Haiku workers):**
  - The rules refused the unfold, fairly. "unfold 3 (by area)": coupling was 0/4 = 0.0, but c2 (textstats) had decision load low, low (needs med+), and the parent load was below the breaking point: delegate would need ~13.5k context and 9 decisions (breaks at 30000 / 14). Delegate won (net +1.50 vs unfold −0.48).
  - A genuine Stage 2 bug showed up: three ready tasks started in one scheduling pass each saw the whole remainder, because the earlier tasks hadn't reserved their shares yet. T3's share ($2.96) didn't fit the $2.47 free, so it was refused (`guard_blocked` budget), and the run ended over_budget at $0.09 with workdays missing.
  - Fix: `Delegation.promised` holds the shares handed out to running tasks; `_share` subtracts those not yet held. The test fails without the fix.
- **demo-10** (new): the re-check's suggested goal. It has three areas, each bigger than demo-09's: `ledger` (accounts, splits, recurring with month-end clamping, envelopes with carry-over, JSON v1→v2 migration), `csvio` (amount/date parsing with ambiguity, a mapped bank CSV import with line errors, dedupe, round-trip export, a CLI) and `reports` (monthly summary, largest-remainder percentages, month over month, top payees, text/markdown/html rendering, a CLI). They share no code. Hidden tests were checked against a scratch reference (10/10).

- **demo-10 auto, live, first run (650ff002, Haiku workers): unfold accepted, run failed.**
  - The decision: "unfold 3 (by area)" won with net +1.55 (delegate would need 16 decisions and 19.8k context, past the breaking point of 14; coupling 0.0; every child had med decision load). It was the first accepted unfold in auto mode.
  - Three genuine driver bugs showed up:
    1. One activity touched `tests/`, which overlaps every `tests/test_*.py`. Test-only activities glued into one group, which joined the ledger child: c1 had to write the csvio and reports tests, and c2/c3 owned no test file. c2's worker then wrote `tests/test_c2_amounts.py` outside its slice (`guard_blocked`, correctly not retried).
    2. Cross-cutting done checks went to one child: dc47 "each package has its own test file" and dc48 "no package imports another". c1's retry stopped with need_help on dc47, and the failure rule failed it.
    3. c1's first attempt ran out of turns, not money. 97 carved turns for an 8-task plan, and the 8-turn share floor stopped T3. That is the demo's limit (task.yaml `max_turns` 200), not a rule.
  - c3 (reports) finished, passed its audit and was merged. The run ended failed at $0.74.
  - Fixes:
    - (1) Test/doc-only activities never glue to each other. Each attaches singly to the group of its dependencies.
    - (2) An activity whose dependencies span several children, and any done check whose text names another child's files or top folder, stays with the parent. The candidate shows it as `parent_keeps` plus a rule row "parent keeps the cross-cutting part". Integration routes those checks to the parent's own worker (with the check's text and `tests/parent/` plus the held paths). The structure section lists `held`.
    - (3) demo-10's `max_turns` is now 400. No evaluator rule or threshold changed.
  - Tests:
    - demo-10's live activity model gives each package its tests, and dc46/dc47/dc48 stay with the parent;
    - a kept check routes to the parent;
    - demo-05's expectation is updated: its API+UI tests span both children, so the parent keeps them.

- **demo-10 re-run (f5a207b6):** the unfold was refused. The model gave 9 activities, 14 projected decisions: exactly the breaking point (needs more than 14). Delegate failed integration after 2 rounds, hidden tests 8/10, $0.29. The grouping fixes held: each package's tests went to its child, and the parent kept dc20/dc32. No threshold was changed.
- **Report:** [stage3_report.md](stage3_report.md). Stage 3 closed.

## Next
- Stage 4 (an accepted live unfold that passes is carried there as an open item).

## Open issues
- Re-check of notified siblings is the end-of-run spot check, not a mid-run re-queue of their tasks.
- Commitment progress is coarse for an execute child (0/1 until done), so drift there means "spent most and not finished".
