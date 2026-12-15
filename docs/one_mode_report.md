# One mode: report

There are no modes any more. `vsm run "goal"` (or New run: one goal box, a budget, and engine/model under
Advanced) gives Sutra a goal. Every unit's agent decides for itself whether to **work_myself**,
**hand_out(tasks)**, **divide(parts)**, **ask_for_help** or **raise_alarm**. It decides at the start, and
a worker or task may divide **mid-work**. The kernel (S3/S5 as code) computes the evidence, enforces the
hard limits and refuses a choice that breaks one; the agent then chooses again. The run page's first tab
is a graphical, zoomable **VSM** view: Beer's diagram per unit, drawn from the run's events.

Plan: [one_mode_plan.md](one_mode_plan.md). Built by Claude Opus 5.5 subagents A1, A2, A3, B1 and B2,
each in its own worktree, with integration done by hand. No Codex/GPT.

## Kernel: the agent decides, the kernel guards

- **The choice (S3), [kernel/choice.py](../kernel/choice.py).**
  - After the charter, each unit makes one cheap structured `choose` call (role `chooser`, Haiku,
    [roles/chooser.md](../roles/chooser.md)).
  - The prompt carries the evidence: the size numbers; for a job with ≥ 8 done checks, also the activity
    model, drivers and the evaluator's candidates (net benefit, coupling, projected decisions vs the
    breaking point 14, rule results); the hard limits already out of reach; and what the old fixed rule
    would pick.
- **The check (S5).** Code checks the choice against the **hard limits only**:
  - depth 3, 12 units made / 8 live;
  - the minimum budget per child;
  - disjoint ownership and checkable done checks per child, each child strictly smaller;
  - max children;
  - rights from the functions table;
  - hand_out needs a valid plan with ≥ 2 parallel parts.

  The soft evaluator rules (coupling, breaking point, sibling links, decisions of its own) are shown and
  logged as advice (`hard: false`). No threshold changed. A refusal resumes the chooser with the reasons;
  after 3 refusals the kernel falls back to work_myself.
- **Events.**
  - `unit_choice` (`s: "S3"`, tool, reason, when, attempt, by, forced, evidence);
  - `unit_choice_checked` (`s: "S5"`, accepted, rules [{rule, passed, detail, hard}], refused, next);
  - `unfold_decision` / `work_mode_chosen` are still written for old readers.
- **Mid-work divide, [kernel/midwork.py](../kernel/midwork.py).** A worker or task worker may end with
  `status: "need_divide"`. The kernel logs it as `unit_choice` with `when: "mid_work"`, applies the same
  hard-limit check, and applies it through the Stage 5 safe change protocol:
  - **a work_myself unit:** `split` (its slice is grouped by the evaluator; the unit becomes a parent);
  - **a hand_out task:** the new operation **`promote`**. The task becomes a child unit
    `<unit>.<tid>` with the task's files, done checks, its share as its carve, and its partial files as
    seed. The child is a full unit with the same tools. Its result merges back as the task's;
  - **a refusal:** the same worker session resumes with the reason and finishes the job itself.
- **Entry points.**
  - `--mode` is gone from the CLI help, the API and the UI. A hidden `--mode` forces a tool for
    debugging and tests, logged `forced: true`, and is still checked against the hard limits.
  - New: `vsm run --budget` and `budget_usd` on `POST /api/runs` ($0.10–$20).

### Fixes from run 62fd9a8d

62fd9a8d ended `over_budget` with 47% of its money left. It had 20 of 80 turns left, which gave 2 fix
tasks plus a full audit share 6 turns each, below the floor of 8.
- **`budget_short`:** a new status for "a task/child share can't be reserved". It also covers a child
  carve that doesn't fit and a carve that can't be restored on resume. `over_budget` now means real
  overspend only.
- **Fix rounds sized from what's left:** a fixed audit reserve (one reviewer call) instead of a whole
  extra share, and a floor per fix task. The fixes with the most problems run first; the rest are logged
  as `fix_skipped`. A 62fd9a8d-shaped replay (60/80 turns, $1.05/$2) now runs its fix round.
- **Web apps:**
  - client logic goes in plain ES modules, and tests import the **shipped** modules and run with
    `node --test` (no npm);
  - the audit runs `node --test` through `sandbox/manager.py` (two doors);
  - a done-check test that only reads a shipped file as text and checks that strings exist is flagged
    `hollow`;
  - the reviewer names text-only tests and endpoints the UI never calls as high severity.

### Found and fixed during integration

- **Ledger turn hold.** A call without an explicit share held *every* free turn. A parent call in flight
  (decide, renegotiate, choose) therefore made its siblings' calls and child carves fail: the "60 held by
  running calls" flake A1 and A2 both saw. A lone call now holds at most its own turn cap.
- **One S-tag mapping.** `log/events.py` (`VSM_OF`) and `ui/web/src/lib/stag.ts` disagreed on about
  10 event types. They are aligned, health is S3 as specified, and `tests/test_stag_mapping.py` keeps
  them equal. The runs index gains a `systems` column, so the run card glyph is exact.
- **Evidence gate (found by the live run, below).** The size rule called a 14-check app "small" because
  it named no files, so the chooser never saw the evaluator. Units with ≥ 8 done checks now get the
  activity model and evaluator as evidence. The old rule of thumb is unchanged, and so is the fake
  chooser's default.
- **"mode" wording.** The kernel's forced-tool reason said "--mode delegate", which leaked "mode" into
  the UI. It now says "forced by a debug switch: hand_out".

## UI: the VSM is the centre

- **VSM tab (first and default), `ui/web/src/run/vsm/`.**
  - One level = one unit, drawn as Beer's diagram:
    - S5 identity: the goal, with TASCOI on hover;
    - S4: proposals and diagnoses, plus the "outside & future" oval, greyed "not monitored yet";
    - S3: budget used/left and health;
    - S3*: a dashed teal channel to each S1;
    - S2: a yellow rail with an arrow into each local management box;
    - S1: one circle per task or child unit, each with its environment oval (owned files) and local
      management box (status, spend);
    - the algedonic loop: red dashed, pulsing while an alarm is open.
  - Colours are Beer's legend, as `--sys-*` tokens in light and dark.
  - A child unit's circle holds a live miniature of its own VSM. Zooming in is semantic: the circle grows
    into the full diagram, with zoom tied to transforms and opacity (320 ms; measured headless 331–363 ms
    in software rendering).
  - Breadcrumbs, "Level n of N", and a data-built caption. Free pan/zoom, fit to screen, a minimap for
    deep trees. "+n more" beyond 7 S1s; a dot below 2 levels of miniatures.
  - Clicking a box opens the events behind it. A step replay (Previous / Play / Next · Step k of K)
    builds the diagram in order; live runs follow the tail.
- **No modes.**
  - New run is a goal box, a budget, and Advanced (engine, model).
  - Run cards show the tree shape (units, depth, tasks) and a mini VSM glyph of the systems used.
  - Decisions shows each unit's own choice ("chose to divide into 3 viable units because …") with the
    kernel's check, including mid-work choices.
  - S-tags in the legend colours on every event row, decision card and Regulation panel.
  - Status `budget_short` shows as a warning.
- **Fixtures** (`ui/web/src/fixtures/v2/`, one line each in `vsm_fixtures.ts`):
  - real runs 830da318 (2 levels), 62fd9a8d, and the live one-mode run 4c54ba5d;
  - a **fake-engine recording** of a task that divides mid-work and is promoted to a unit;
  - a labelled contract sample.

## The live run: 4c54ba5d

62fd9a8d's exact goal text ("create me a google calendar clone …"), $2, no forced tool, claude.

| Unit | Chose | Its reason | Kernel's check |
|---|---|---|---|
| u-4c54ba5d (root) | **work_myself** | "The evidence says small job: size unknown, 0 files named, and the 14 done checks are tightly coupled (one auth, one event model, one database, one calendar UI). Splitting would add coordination cost without real parallel parts, so I'll build it myself." | accepted ("work_myself is always allowed") |

Then:
- **The work.** One worker built a stdlib Python server, a database layer, and a client in ES modules
  with `node --test` tests.
- **Audit round 0:** `js_tests` 0/13. The JS tests needed a server URL that `node --test` alone didn't
  give. After rework: 13/13 JS and 16/16 Python.
- **Audit round 1:** the reviewer found one high: the charter's database check names PostgreSQL/Supabase,
  but only SQLite runs, and the PostgreSQL path is tested with a fake driver.
- **Algedonic loop:** the alarm "audit failed twice" went to S4, which proposed `change_approach`; S5
  refused it (scope). Rework round 2 made PostgreSQL the default.
- **The reviewer then found:** "no test runs against a real PostgreSQL". It also found medium findings
  that the DOM wiring in `main.mjs` is never executed by a test: the new web-app rules at work.
- **Result:** **failed** after 2 rework rounds, $1.52 of $2, 6 m 37 s. The report says so; it never
  claims done.

**Compared with 62fd9a8d** (which asked for unfold, was refused, delegated 5 tasks and ended
`over_budget` at $1.05 with the reviewer flagging substring tests):
- this run chose for itself;
- its JS tests really ran the shipped modules under `node --test`;
- it failed honestly, on a requirement it could not meet in the sandbox (a real PostgreSQL server).

**What the live run taught us:**
1. **No evaluator evidence.** The root chose without the activity model or the evaluator's numbers: the
   size rule's "small" (0 files named) skipped them. Fixed after the run (the evidence gate above) and
   tested with the fake engine. Not re-run live, since only one live run was allowed.
2. **"e.g." became a hard check.** The charter turned "database backing (e.g., PostgreSQL/Supabase)" into
   a done check that needs a real PostgreSQL server, which the sandbox doesn't have. That is a grounding
   issue in S5 (an example treated as a requirement). Open.

## Tests

- **Python:** **478 passed, 0 failed**: the final full run on the merged branch, after the last changes
  (`-n auto -m "slow or not slow"`, `var/last_test.txt`).
- **Fake-engine tests added:**
  - `tests/test_choice.py`: each tool chosen; a hard-limit refusal and the re-choice; 3 refusals → fallback;
    a forced debug tool;
  - `tests/test_mid_work_divide.py`: a task divides mid-work and becomes a unit through `promote`; a
    work_myself unit splits; refusals at max depth and for too little money; a pause inside a promoted
    child;
  - `tests/test_budget_short.py` and `tests/test_js_audit.py`;
  - `tests/test_stag_mapping.py`;
  - the lone-call turn-hold test in `tests/test_unit.py`.
- **Vitest:** 160 passed, including the VSM model, replay, zoom state, breadcrumbs, captions, layout, and
  every fixture through every replay step. `npm run build` passes.

## Screenshots (`docs/screenshots/one-mode/`, light + dark)

- `vsm-830da318-level1-*`, `vsm-830da318-level2-c2-*`: level 1 and a zoomed level 2
- `vsm-62fd9a8d-level1-*`, `vsm-62fd9a8d-replay-mid-*`: replay mid-run
- `vsm-live-4c54ba5d-level1-*`: the live one-mode run
- `vsm-fake-promote-level1-*`, `vsm-fake-promote-level2-t1-*`: a task promoted to a unit mid-work
- `vsm-contract-sample-*`: refusal, re-choice, hover and side sheet
- `vsm-zoom-01..07.png`, `vsm-zoom.gif`: a zoom sequence
- `b2-*`: New run, Runs, Decisions, Timeline, Regulation, styleguide

## Open issues

- **Charter grounding:** an example in the goal ("e.g., PostgreSQL") can become a done check the sandbox
  can't meet (above).
- **Extra call per unit:** every unit now makes one choose call (~$0.002). Deep, tightly carved units feel
  it (a 3-level fake needed 120 root turns).
- **Fake recording status:** the fake-engine recording has no `run_finished` (it comes from a test), so its
  card says Running.
- **S4 outward:** S4 doesn't look outward yet. The oval stays "not monitored yet" until an `s4_scan`
  event exists.
- **Timing-heavy tests:** two tests each failed once under heavy load during integration and passed on
  every rerun (`test_choice::test_divide_builds_children…`, `test_mid_work_divide::test_a_task_divides…`).
  Watch for them.
