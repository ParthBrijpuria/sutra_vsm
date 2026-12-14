# Stage 3 report: one level of unfolding

A unit can now become a parent of child units. Each child has its own charter, budget, box and audit. Code decides whether to split, and the rules can refuse; a refusal is logged with its numbers.
Plan: [stage3_plan.md](stage3_plan.md). Step-by-step log: [stage3_progress.md](stage3_progress.md).

## What was built

| Step | What | Where |
|---|---|---|
| 1 | Child units: budget carved from the parent ledger, own sandbox ("box"), slice as Edit rules plus an ownership diff, depth limit 1, shared cancel, usage gate and worker semaphore | `kernel/child.py`, `kernel/orggraph.py` |
| 2 | Activity model (one Sonnet call, validated in code: ids, deps, acyclic, done-check coverage, traced to the goal) | `kernel/activities.py` |
| 3 | Drivers: environment and coupling in code, one Haiku call for labels against fixed lists | `kernel/drivers.py` |
| 4 | The unfold evaluator: execute / delegate / 1–2 groupings, per-child S1 rules, coupling, load threshold, hard limits, net benefit; a forced mode never waives a rule | `kernel/mode.py`, `kernel/org.py` |
| 5 | Contracts first: child charters (code fills the structure, one call writes the wording, grounded in the parent charter), registry of interfaces, proposals decided by the parent | `kernel/contracts.py`, `kernel/org.py` |
| 6 | Children in parallel, merge under the parent's escape watch, commitments (drift and stall), renegotiation (extend, move, trim), failure rule (retry, absorb, fail) | `kernel/org.py` |
| 7 | Integration: spot checks on the merged result, fixes routed to the owning child or to the parent's own worker, the `structure` section, org load | `kernel/org.py`, `kernel/report.py`, `kernel/loadmeter.py` |
| 8 | UI (design subagent): Organization tree, Decision, Activities, Registry, Oversight; audit-fix events (child decisions, parent fixes, overshoot, pushed registry, spot checks) | `ui/web/src/components/Unfold.tsx` |

## Independent audit and fixes (796b600)

| Item | Fix |
|---|---|
| B1 sibling-box writes | A child's lone worker runs in a workspace copy; the kernel copies its changes back into the box, which an escape watch holds to a manifest. It is checked before and after each work call, before copy-back and at the end. A foreign write → `guard_blocked` escape, nothing merged, no retry. |
| B2 kernel unfold limits | `limit_problems` runs before any carve: done checks a proper subset, sources grounded, coverage ≤ 90% of the goal's words, usd ≥ minimum (re-checked after the contract calls), `max_children`, no registry in a slice. |
| S1 spot checks | Each done child's charter done checks re-run on the merged result (Stage 2 runner, hollow detection) and are compared with the child's report → `report_mismatch`, trust low. |
| S2 registry push | An accepted change is written into every live affected sibling's box, with a note on its next call. |
| S3 cross-cutting fixes | Failures on files no child owns go to the parent's own worker, with Edit rules for exactly those paths (`parent_fix`). |
| S4 overshoot | `over_usd` / `over_carve`, charged to the parent's reserve; below zero → `stop_all` kills every process. Every unfold test asserts conservation. |
| S5 failure rule | Retry once narrowed (cap = first share), then absorb (≤ 1 done check) or fail; `child_decision`. |
| S6 stall and trim | Stall triggers renegotiation; trim drops done checks to the parent. |
| Minor | `stop_all` kills processes; execute-mode children can propose interface changes; tests-only and doc-only activities join what they test or document. |

Re-check of 796b600 (independent): B1, B2, S1–S5 fixed, tests real. Three small items, done in 9f81fc9:
- (a) the stall timer only moves when a child's done count changes, so spending without progress is flagged after `stall_s` (test with rising spend, flat progress);
- (b) the hollow-test spot check asserts `report_mismatch` for `.c2`;
- (c) child boxes are `children/<cid>-<n>-<random hex>`.

## Tests

- Full suite on main at the close: 294 passed in 97 s (`-m "slow or not slow"`, tee'd to `var/last_test.txt`). The default (fast) run skips the slow unfold and delegate tests.
- Unfold coverage: `tests/test_unfold.py`, `tests/test_unfold_audit.py` (B1, B2 ×6, S1–S6, kill on cancel, parent-kept checks), `tests/test_child.py`, `tests/test_evaluator.py` (with the live demo-05 and demo-10 activity models as regressions), `tests/test_delegate.py` (the share fix).

## Live runs

Rules and thresholds were never loosened to make a split happen. Only genuine driver bugs were fixed between runs.

| Run | Task, mode | Structure chosen | Result | Cost |
|---|---|---|---|---|
| 02558906 | demo-02, auto (before the audit fixes) | execute (small job, no model call) | done, hidden tests 8/8 | $0.27 |
| 0216b9f7 | demo-06, `--mode unfold` (before the fixes) | unfold **rejected** → delegate | failed integration after 2 rounds | $1.36 |
| f1228813 | demo-02, auto | execute | done, hidden tests 8/8 | $0.099 |
| c2f0686d | demo-05, `--mode unfold` | unfold **rejected** → delegate | done after 1 fix round | $0.70 |
| 277dff1f | demo-09, auto (Haiku workers) | unfold **rejected** → delegate | over_budget: T3 refused a share (bug, fixed) | $0.09 |
| 650ff002 | demo-10, auto (Haiku workers) | **unfold 3 accepted** | failed: c1 and c2 failed (3 bugs, fixed in 54d35df); c3 done and merged | $0.74 |
| f5a207b6 | demo-10, auto, re-run after 54d35df | unfold **rejected** → delegate | failed integration after 2 rounds; hidden tests 8/10 | $0.29 |

**demo-06, rejected.** The 2-child grouping made a child of the tests-only activity, which fails S1 "decisions of its own"; a README shared by the ledger and web activities merged the rest into one group. Driver bug fixed afterwards: tests-only activities join the group of what they test.

**demo-05, rejected.** Activities: A1 API (`sharing/api.py`), A2 web UI, A3 serve the UI (`sharing/api.py`, deps A1, A2), A4 README note (dep A2), A5 tests (deps A1–A3). "unfold 3 (by area)" failed twice: the README-only child had decision load below med, and coupling was 3/7 = 0.43 > `max_coupling` 0.34. The API serves the UI and the tests span both, so this really is one system; refusing was correct. Driver bug fixed afterwards: a doc file is no area (1bd1083); offline the grouping is now [[A1,A3,A5],[A2,A4]], still coupled.

**demo-09, rejected (277dff1f).** Three independent stdlib packages, coupling 0/4 = 0.0. The textstats child's decision load was low/low, and delegate would need only 9 decisions and ~13.5k context (breaking point 14 / 30000), so delegate won (net +1.50 vs −0.48). The run then showed a real Stage 2 bug: tasks started in one scheduling pass each saw the whole remainder because earlier ones hadn't reserved yet, so T3's $2.96 share didn't fit $2.47 free. Fixed in 079507a (`Delegation.promised`), with a test that fails without the fix.

**demo-10, accepted, then failed (650ff002).** It was the re-check's suggested goal (expense ledger + bank CSV import/export CLI + report generator), bigger per area. The model gave 10 activities, 16 projected decisions and 19.8k context: past the breaking point. "unfold 3 (by area)" won with net +1.55, coupling 0.0. It was the first accepted unfold in auto mode. Three genuine bugs (fixed in 54d35df; **no evaluator rule or threshold changed**):
1. One activity touched `tests/`, which overlaps every `tests/test_*.py`. The test-only activities glued together and all landed in the ledger child, so c2/c3 owned no test file. c2's worker then wrote a test outside its slice, which the kernel blocked (correctly not retried).
2. Cross-cutting done checks ("each package has its own test file", "no package imports another") went to one child, which could never pass them. Its retry stopped with need_help, and the failure rule failed it.
3. The demo's turn limit was too tight for an 8-task child plan (97 carved turns, 8-turn share floor). That's a task setting (`max_turns` 200 → 400), not a rule.

c3 (reports) finished, passed its own audit and was merged. Fix: test- and doc-only activities never glue. Each attaches singly to the group of what it tests. One that spans several children, and any done check naming a sibling's files or folder, stays with the parent (`parent_keeps`, a visible rule row), and integration routes it to the parent's own worker.

**demo-10 re-run, rejected (f5a207b6).** The grouping fixes worked: each package's child got its own tests, and the parent kept dc20/dc32. But this time the model gave 9 activities, 14 tasks and 14 projected decisions: exactly the breaking point, not above it. So "parent load above the breaking point" refused the unfold (it would have netted +0.97), and delegate ran. Delegate failed its integration audit after 2 fix rounds (envelope carry-over), hidden tests 8/10, $0.29. The threshold was left alone, as asked.

**What the live evidence says.** The evaluator refuses splits for the right reasons: coupled systems (demo-05/06), and jobs whose delegate load stays under the breaking point (demo-09, the demo-10 re-run). It accepts a genuinely overloaded, decoupled job (demo-10 first run). The accepted run surfaced three driver bugs, now fixed and tested offline. **Open: an accepted live unfold that also passes.** It wasn't re-run again, per the instruction not to loop on demos. The decision sits right at the threshold for this goal, so the outcome depends on the activity model's granularity.

## Remaining gaps

- **Per-child OS isolation is the real fix for B1.** Boxes are separate folders with unguessable names and a manifest watch, but every child runs as the same OS user. A write into a sibling's workspace copy *during that sibling's own call* can't be told apart from its own work (the same reach as Stage 2's task workspaces).
- Re-check of notified siblings is the end-of-run spot check, not a mid-run re-queue.
- Commitment progress is coarse for an execute child (0/1 until done).
- An accepted live unfold that passes integration (see above): carried into Stage 4's step 10.
- A nested registry scope (a grandchild sees only its parent's registry) and an upward proposal path from a nested parent: carried into Stage 4.
- The evaluator's per-task slope is calibrated from two 3-task Stage 2 runs; it is an assumption, stated in engines.yaml.
