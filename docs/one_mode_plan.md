# One mode: every unit decides, the kernel guards (plan)

Parth's intent: there are no modes. `vsm run "goal"` gives Sutra a goal. Every unit is a potential
viable system: its agent feels the size of its own work and chooses, at the start or mid-work, to
**work_myself**, **hand_out(tasks)** or **divide(parts)**, or to use the algedonic channel
(**ask_for_help**, **raise_alarm**). The kernel (S3/S5 as code) computes the evidence, enforces the
hard limits and refuses a choice that breaks one. The agent then chooses again.

## What changes (read from the code and run 62fd9a8d)

Today `kernel/mode.py` (rule + evaluator) and `kernel/org.py:decide_structure` pick the structure in code.
`unit_runner._choose_mode` runs it once, at the start, from `--mode`. In 62fd9a8d, "asked for unfold" was
refused and the run fell back to delegate: 5 tasks, $1.05 spent. The review then found tests that only
did substring checks ("hollow"). The fix round never ran: 20 of 80 turns left / (2 fix tasks + 1 audit
reserve) = 6 turns < `MIN_TASK_TURNS` 8. That surfaced as `over_budget`, although only 53% of the money
was spent.

## Design

1. **The choice call (S3).**
   - After the charter, each unit makes one structured `choose` call: role `chooser`, a cheap model, its
     own role prompt `roles/chooser.md`.
   - The kernel first builds the **evidence** and puts it in the prompt:
     - the Stage 2 size numbers (done checks, files named);
     - for any job that isn't tiny: the activity model + drivers + `mode.evaluate` (candidates, terms,
       net, coupling, projected decisions vs the breaking point 14, rule results).
   - Hard limits the unit already can't pass (depth, units left, minimum budget per child) are stated
     up front.
   - Output schema:
     `{tool: work_myself|hand_out|divide|ask_for_help|raise_alarm, reason, parts?: [{title, activities|owns}], question?, alarm?}`.
2. **The kernel's check (S5).**
   - Kernel code checks the choice against the **hard limits only**:
     - max depth 3, 12 units made / 8 live (`kernel/tree.py`);
     - min budget per child (`min_child_usd`);
     - disjoint ownership, each child inside the unit's slice;
     - each child strictly smaller, with checkable done checks;
     - max children;
     - rights from the functions table (`kernel/functions.py`).
   - hand_out needs a valid plan with ≥ 2 tasks. Width 1 is refused: "nothing to hand out in parallel".
   - The soft evaluator rules are **advice**, shown and logged, never binding on the agent: coupling,
     breaking point, sibling links, decisions of its own. Their thresholds are unchanged.
   - A refusal goes back to the agent with the reasons. At most 2 re-choices, then work_myself, which
     always passes. The fallback is logged as the kernel's.
3. **Mid-work divide.** A worker (work_myself) or a task worker (hand_out) may end with
   `status: "need_divide"` and a reason. The kernel turns it into a Stage 5 protocol change:
   - **work_myself unit:** checkpoint the unit's files, then `restructure.split` of the unit (the
     evaluator groups its slice), then the protocol applies it; the children run and the parent
     integrates.
   - **hand_out task:** a new protocol op, `promote(task)`. The task becomes a child unit with the
     task's owns, done checks and its budget share as its carve, its partial files as seed, and the
     same tools. The delegation waits for it like any task, and merges its result through the
     existing child-report path.
   - Both log `unit_choice` (`when: "mid_work"`) and `unit_choice_checked`. The protocol's own events
     (`restructure_proposed/checked/applied`) follow.
4. **No modes at the entry points.**
   - `vsm run "goal"` and `POST /api/runs` take no mode. `--mode` stays only as a hidden debug/test flag
     (`hidden=True`), and as `options["mode"]` for tests.
   - With a forced mode, the agent's choice is replaced by the forced tool and logged as `forced`.
     Hard limits are still checked.
5. **62fd9a8d fixes.**
   - **New status for a share that can't be reserved:** `UnitStatus.budget_short`, with the run detail
     "not enough budget left for a task's share". `over_budget` stays for real overspend (ledger spent
     > budget) only.
   - **Fix tasks are sized from what is left:** money and turns are split over the fix tasks, keeping a
     fixed audit reserve (one reviewer call) instead of a full extra share. There is a floor
     (`MIN_TASK_USD` / `MIN_TASK_TURNS`). If not all fix tasks reach the floor, the most important run
     (most findings first) and the rest are logged as skipped. A run with ~45% left runs its fix round.
   - **Web apps:**
     - role prompts (worker, task_worker, planner, chooser): client logic goes in plain ES modules
       (`.mjs`, no bundler); tests import and run the SHIPPED modules with `node --test` (no npm);
     - audit: when the project has `*.test.mjs` / `*.test.js`, run `node --test` in the clean copy,
       through `sandbox/manager.py` (two doors);
     - **hollow test check:** a done-check test that only reads a shipped file as text and asserts a
       substring/id/regex exists (no import, no execution) is flagged `hollow`. The reviewer prompt
       names it too.

## Event contract (shared by kernel and UI)

```
unit_choice          s:"S3"  unit_id, tool, reason, when: start|mid_work, attempt (1..3), by (unit id or task id),
                             forced: bool, parts?: [...], tasks?: n, evidence: {inputs, candidates:[{kind,name,net,
                             passed, rules:[{rule,passed,detail,hard}]}]}
unit_choice_checked  s:"S5"  unit_id, tool, accepted: bool, attempt, rules: [{rule, passed, detail, hard}],
                             refused: str|null, next: proceed|re_choose|fallback
```

- `unfold_decision` and `work_mode_chosen` are still written, for old consumers and replays. The UI shows
  the choice from `unit_choice*` when present, and from them for old runs.
- New status: `budget_short`.
- Every event's S-tag comes from `ui/web/src/lib/stag.ts` (one mapping). Colours are the `--sys-*`
  tokens in `ui/tokens.css`. An event may carry its own `data.s`.

## Work split (Claude Opus 5.5 subagents only, each in its own worktree off `one-mode`)

| Part | Owns | Delivers |
|---|---|---|
| **A1 choose** | `kernel/choice.py` (new), `kernel/mode.py`, `kernel/org.py` (decide_structure), `unit_runner._choose_mode`, `kernel/child.py` mode, `roles/chooser.md`, `engines.yaml` role, `cli.py`, `ui/server/app.py` (mode param), fake-engine handler for `choose` | The choice call, evidence, hard-limit check, re-choice, fallback, events. Tests: each tool chosen, refusal and re-choice, forced debug mode, CLI/API without mode |
| **A2 fixes** | `kernel/delegate.py` (`_share`, fix sizing, waiting status), `kernel/unit.py` status, `kernel/org.py` fix sizing (`run()` fixes loop only), `kernel/audit.py`, `sandbox/manager.py` (`safe_node_test`), roles worker/task_worker/planner/reviewer web-app rules | `budget_short`, fix-round sizing, `node --test` audit, hollow text-only tests. Tests for each, incl. a 62fd9a8d-shaped replay (60/80 turns) whose fix round runs |
| **A3 divide mid-work** | `kernel/protocol.py`, `kernel/restructure.py` (`promote`), worker/task schemas (`need_divide`), `unit_runner._work` / `_execute_rounds` hook, `delegate.py` task-result handling of need_divide | Worker or task calls divide → protocol change → child unit → merge. Tests: a task that calls divide mid-work and becomes a unit; execute unit divides mid-work; hard-limit refusal at depth max |
| **B1 VSM tab** | `ui/web/src/run/vsm/**` (new), RunPage tab registration (first tab "VSM"), router `RUN_TABS` | Beer's diagram per unit, live; S5/S4/S3/S3*/S2/S1/algedonic boxes; click → events; S1 child → zoom with breadcrumbs; replay scrubber; the unit's choice + kernel check |
| **B2 UI rest** | NewRunDialog, RunsPage/run card, Decisions tab, Timeline rows, Regulation panels, Overview copy, `api.ts` (no mode), styleguide entries | One goal box + budget + Advanced (engine/model); no "mode" wording; run card tree shape + mini VSM glyph; S-tags everywhere via `lib/stag.ts`; choice cards in Decisions |

Order: A1, A2, B1 and B2 run in parallel. A3 starts once A1 lands, because both touch the choice
events and `unit_runner`. Then I:
- merge;
- record a fake-engine run with every tool as the UI fixture;
- run the full suite once;
- do ONE live run, "create me a google calendar clone" (62fd9a8d's goal text, $2);
- write `docs/one_mode_report.md`;
- take light and dark screenshots;
- merge to main, push, restart :8787, and stop.

## Not changing

The evaluator's thresholds (breaking point 14, coupling 0.34, ...), the two doors, subscriptions only,
permissions and hidden tests.

## Addendum: the VSM view is a graphical, zoomable Beer diagram

These are Parth's follow-up instructions. The reference images are `docs/refs/vsm_beer_diagram.png` and `docs/refs/vsm_recursive_zoom.png`.

**Colours** (`--sys-*` tokens, light + dark): S1 green, S2 yellow, S3 blue, S3* teal, S4 orange, S5 pink, alarm red.

**One level is one unit:**
- S5 identity: the goal, with TASCOI shown on hover.
- S4: proposals and diagnoses, linked to an "outside & future environment" oval. The oval is greyed out, marked "not monitored yet".
- S3: budget and health.
- S3*: a dashed teal channel to each S1.
- S2: a yellow rail with an arrow into each local management box.
- S1: one circle per task or child unit, each with its environment oval (owned files) and local management box. A child unit's circle holds a live miniature of its own VSM.
- Algedonic loop: a red dashed loop from the S1s to S5. Raised alarms pulse.

**Zoom:**
- Semantic zoom into a child, under 400 ms.
- Breadcrumbs; "Level n of N", with a caption built from the run's data.
- Free pan and zoom, fit to screen, and a minimap for deep trees.
- Up to 7 S1s, then a "+n more" stack. Miniatures go down to 2 levels, then a dot.

**Clicks and replay:**
- Clicking a system opens a side sheet with the events behind it.
- Replay controls: "Previous / Play / Next · Step k of K".
- The view updates live while a run is going.

**Fixtures:** 830da318, 62fd9a8d, a contract sample, and later the fake-engine recording and the live calendar run. This is part **B1**, which replaces the earlier B1 brief.
