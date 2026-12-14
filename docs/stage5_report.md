# Stage 5 report: the organisation restructures itself

**Status:** built and checked on the fake engine. The step 9 live demos were **skipped** by Parth's decision (2026-12-15). Restructuring stays a future goal. Main is at the merge of `stage5`.

## What was built

- **Org-graph versions** (`kernel/orggraph.py`). Every structural change is saved as a version with its diff, parent, op, reason and approver. A rollback restores an earlier version.
- **Operations** (`kernel/restructure.py`): split, merge, recharter, reassign, adjust_rights. Each is a pure plan with an id. A change moves live tasks, files, the interface registry and ledger carves. Budget is conserved across every op, and tests check it.
- **Health monitor** (`kernel/health.py`). Six signals come from unit events: budget ahead of progress, repeated audit failures, rising escalations, heavy messaging, few decisions (managers only, never the root), and report mismatches. Thresholds and windows are in `engines.yaml`, and every signal carries its evidence.
- **Diagnosis** (`kernel/diagnosis.py`). A Sonnet call makes at most 2 diagnoses per unit. A local fix is tried first. It goes structural only if the signal persists after the fix and a new attempt. Diagnosis spend is gated on the restructuring budget.
- **Safe change protocol** (`kernel/protocol.py`), run in order:
  1. Anti-oscillation and cooldown checks run first.
  2. Authority (functions table) and affordability (S3) are checked.
  3. Only the affected units are paused, at a checkpoint.
  4. The transfer happens and the new version is saved.
  5. The units resume.
  6. The effect is measured with the same health signals.
  7. A code rule rolls the change back if health got worse.

  Refusals caused only by a busy unit are retried once it is idle. A goal change or a loosened constraint asks the human. The question carries the structural version, so a stale "yes" is refused.
- **Who decides** (`kernel/decide.py`): reads the functions table. Every check is logged once per stage (authority, protocol, human) with its rule.
- **Load meter:** diagnosis and restructuring are reported as their own management bucket.
- **UI:** restructuring views (signal → diagnosis → decision chain → version diff → rollback), keyed by plan id. The fixture comes from a real fake-engine run (`ui/web/scripts/make_stage5_fixture.py`).

## Scenarios (fake engine, `tests/test_stage5_scenarios.py`, in the default suite)

All of these are whole runs through the real kernel. Each finishes with budget conserved.

| # | Scenario | Signal → diagnosis → change | Result |
|---|---|---|---|
| 1 | A task that grows (requirement change mid-run) | budget_ahead_of_progress, local fix, persists → split | split applied at a checkpoint; carve + children = old budget; run done |
| 2 | A unit with nothing to decide | few_decisions over 2 windows → merge into parent | merged; its unfinished checks queued as a parent fix; run done |
| 3 | A unit that can't be trusted | report_mismatch (injected) → adjust_rights interface_changes=never | right narrowed, read by the kernel, next proposal blocked; run done |
| 4 | Rollback | split whose new children keep failing → repeated_audit_failures | health 1 → 2, version restored, original unit finishes; run done |

The scenarios found kernel bugs, all fixed:
- the org graph aliased slice lists;
- the hollow-test check ignored inherited work;
- the persistence rule missed `task_started`;
- a merge moved done tasks;
- a protocol recharter tripped the charter.json watch;
- the effect was sampled once at a fixed time, before a split's new units had done any work. It is now measured once each new unit has finished or been audited enough, capped at 4 windows.

## Audit and re-check

The independent audit of `5d22a61` (`review-stage5-2026-12-15.md`) returned "not done".
- **Re-check of `81389d3`:** B1–B3, S1–S3 and S5–S8 confirmed fixed.
- **Done after the re-check:**
  - M1 (`stage` on restructure_checked);
  - M3 (split carve recorded);
  - M4 (a merge queues the merged child's checks);
  - M5 (an activity reassign moves its done checks and a pro-rata share of money and turns);
  - the S4 gap (version stored with the question; any plain affirmative approves; qualified answers are refused);
  - the M2 residual (a merge into the parent leaves siblings running);
  - S7 (spot-check pytest runs outside merge_lock).
- **Tests:** full suite on `stage5` before the merge: 423 passed. The one failure was `test_ui_api[.venv/pyvenv.cfg-403]`, a worktree `.venv` junction artifact that passes on main. UI: vitest 39/39, and the build is clean.

## Known limits and open items

- **No live evidence.** All four scenarios run on the fake engine only. Scenarios 1 and 3 inject parent-side evidence (commitment samples, report mismatches), and scenario 4 injects failed spot checks. Live Haiku runs, with a 120 s window and the fix-then-persist rule, are untested.
- **Scenario test timing.** Scenario 4 was flaky under load until the measurement fix in `414f6ef`. Since then it has passed in every run, including 3 loaded parallel runs, but the scenarios still use wall-clock health windows. Scenario 3 failed once from timing in a subagent's run. Treat both as a risk to watch.
- **Rollback after a resume:** if a reassign or merge is rolled back after a human-pause resume, only charters are restored, not the moved money.
- **Old questions:** questions saved before the S4 fix have no version, so a "yes" to one is refused.
- **Task reassigns** (not activities) move no money.
- **Measurement is coarse:** the effect is a count of health signals since the change against the window before it. A split whose new units never get audited is judged after 4 windows.
