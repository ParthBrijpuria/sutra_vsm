# Stage 4 report: recursion and regulation

## What was built (steps 0-9)

- **Recursion.**
  - The depth-1 cap became a kernel `max_depth` (3), with run-wide unit caps (12 total, 8 live) in `kernel/tree.py`.
  - Recursion is lazy: a child at `depth < max_depth` runs the same evaluator on its own slice, with areas relative to the slice and nested test folders.
- **Variety control.** The parent sees compact child reports, `parent_context` events and per-parent load.
- **Algedonic alarms.**
  - Four types, raised by code or by a worker's structured field.
  - Routing starts at the raiser's parent; the owner's poll loop acts by a code rule, then resolves.
  - Rate-limited per unit and type; `goal_looks_wrong` and `unsafe_action` are never suppressed.
- **S4 and S5.**
  - S4 runs only on events and only proposes, with a bound per unit.
  - S5 checks each proposal and each child charter against the original goal in code. The parent is the authority.
  - Accepted rescope, resplit and budget proposals change the charter or the carve.
- **Requirement changes.** `vsm require <run> "text"` and the API append to the run's requirement inbox, which the root polls.
- **Functions table + TASCOI.** Charter rights are mapped to functions in code, and unmapped ones are logged. `budget_allocation` and `quality_bar` are enforced in carve, renegotiation and trim.
- **Failure-injection suite** (`tests/test_failure_injection.py`): 8 scenarios, fake engine.
- **UI.** The Regulation view, built by the design subagent.

## Audit fixes (after the independent audit of 0cd443d)

- **B1:** a nested failure cancels only the failing unit's descendants. Test: a grandchild fails, the sibling finishes, the root retries.
- **S1-S6** as above.
- **S6:** a human pause stops new calls without killing running ones, and resume continues from saved state.
- **Minors:**
  - a refused carve no longer leaves a phantom row;
  - refusal alarms go to the right level;
  - TASCOI is filled from the charter;
  - a child's `goal_looks_wrong` goes to its parent first.

## Live runs (demo-11, Haiku workers)

| Run | Mode | Tree | Result | Spend |
|---|---|---|---|---|
| 7977e7ac | auto | root refused unfold: ledger "decision load low" → delegate | failed audit after 2 fix rounds; hidden 14/16 | $0.44 |
| 91edaebd | auto (ledger given budgets/recurrence) | refused: parent not overloaded (12 decisions < 14) → delegate | done; hidden 23/24 | $0.46 |
| 830da318 | unfold at the root | root → c1 ledger, c2 importers, c3 reports; c3 **execute** (small job), c1 and c2 **delegate** (rules, own decision); c2 got no unfold candidate (shared `importers/__init__.py` glued its parts) | children done, spot checks pass, hidden 24/24; root integration failed (routing bug, below) | $0.74 |
| 7ae1c320 | unfold at the root (`importers` a namespace package) | c2 now gets an **"unfold 2 (by area)"** candidate (bank / receipts), refused: slice clash on `tests/c2/` and breaking point (11 < 14) → delegate | **incomplete** (stopped at the timebox, 01:33): c1, c3 done; c2 failed its audit after 2 rounds (first live S4 proposal, accepted by S5); the root was retrying c2 by the failure rule when stopped | $0.71 |

All four runs together cost $2.35 (0.44 + 0.46 + 0.74 + 0.71).

**Live findings and their fixes:**
- **First live S4 trigger** (830da318, root, `audit_failures`).
  - The Sonnet S4 call had `max_turns: 1` and ended with `error_max_turns`, so there was no proposal.
  - Fixed: S4 gets 4 turns (`engines.yaml`).
  - In 7ae1c320 S4 then made its **first live proposal** (c2, change_approach), and **S5 accepted it** (rule `inside_charter`, by the parent).
- **Routing bug** (830da318).
  - The root's held test `tests/parent/test_parent_money_inputs.py` failed on c2's code (`importers/bank`).
  - Both fix rounds went to `_parent_fix`, which may edit only the test.
  - Fixed: when only tests no child owns are named, the kernel reads their imports and routes the failure to the child whose code they exercise. `_parent_fix` is only for files no child owns. Test: `test_a_held_test_failing_on_a_childs_code_goes_to_that_child`.

**Decision (Parth): the delegate breaking point stays at 14 decisions / 30k context.** No recalibration now; that is left to Stage 6. As a result, demo-11 never shows a genuine second level: each proposed sub-unfold projects 11-12 decisions. 7ae1c320 is the last demo-11 run.

## Requirement-change demo

The live demo was skipped (timebox). The evidence is the fake-engine end-to-end test: `vsm require` → requirement inbox → S4 via the run path → S5 decision (`tests/test_s4_s5.py`). The live demo moves to Stage 5's "task that grows" scenario, which uses the same entry point.

## Open issues

- **No accepted live second-level unfold yet.** Every sub-unfold is under the breaking point (kept at 14, Stage 6 recalibrates).
- **Nested slice bug:** grandchild candidates share the parent's nested test folder (`tests/c2/`) instead of getting `tests/c2/<cid>/`. This is a slice clash in `contracts.child_owns` for nested candidates. Found live in 7ae1c320; not fixed.
- **The live requirement-change demo** (moves to Stage 5).
- **Per-child OS isolation:** a child's code can still reach a sibling's live sandbox. Today the escape watch catches this; real isolation is future work.
- **The nested interface registry scope**, and the reviewer diff growing with the subtree.
- **The false-success injection scenario is marked slow** (18 s) and is not in the default run.
