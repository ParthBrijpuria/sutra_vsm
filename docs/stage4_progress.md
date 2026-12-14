# Stage 4 progress (full recursion with VSM regulation)

The plan is in [stage4_plan.md](stage4_plan.md).

Rules (same as Stage 3):
- Commit after each step; push every 2–3 steps.
- While coding, run only the affected tests. Run the full suite once before each commit, tee'd to `var/last_test.txt`.
- Use the fake engine everywhere. Live runs happen only in step 10.
- The work happens in the worktree `C:/Users/Parth/.t3/wt/stage4` (branch `stage4`) while a Stage 3 live run uses the main tree. The branch is fast-forwarded into main once that run ends.

## Done
- **Step 0:** plan written ([stage4_plan.md](stage4_plan.md)), with modules, the event names fixed for step 1, and tests. The Stage 3 leftovers were already closed: the stall timer and the report_mismatch assertion (9f81fc9), and the UI branch (merged in ce09ff0).

- **Step 1:** recursion guards in the kernel.
  - `kernel/tree.py` `RunTree`: one per run, shared through `Ctx.tree`. Caps come from engines.yaml `recursion:` (max_depth 3, max_units 12, max_live_units 8).
    - `admit` is checked in `run_child` after the unfold limits and before any carve. It refuses with `guard_blocked` kind=depth|units, and a refused unit gets no money. A retry is the same unit.
    - It tracks live units at every depth. `cancel_all` sets the run's flag and kills every live unit's processes, logged once as `cancel_propagated` (by, reason, units, killed). `Unfolding.stop_all` and the overshoot stop use it.
  - The depth cap is no longer a constant: a child may unfold while `depth < max_depth`. Asking to unfold at max depth, or creating a child past it, is `guard_blocked` kind=depth.
  - `unit_created` carries `path` (unit ids root → unit).
  - A nested Unfolding adds to the run-wide org graph, takes over a child's box watch (like a delegating child), and keeps the run's one worker semaphore.
  - The evaluator has three new hard rules: depth left, units left in the run, and "inside its own slice" (a child's candidates may only split its own paths).
  - Budget conservation needed no new code: a nested carve is a reservation in its own parent's ledger (test).
  - The strictly-smaller check already compares a child with its own parent's charter, so it holds at every depth.
  - A child's Stage 2 pre-check uses its own charter, not the task's size.
  - Event names for the whole stage are fixed in `log/events.py`: `cancel_propagated`, `parent_context`, `alarm_*`, `s4_*`, `s5_decision`, `functions_table`.
  - Tests: `tests/test_recursion.py` covers depth, the unit cap and the retry count, the live cap, the nested carve, cancel reaching grandchildren, and paths. The Stage 3 depth tests now use `max_depth` 1.

- **Step 2:** lazy recursion.
  - A child decides only once it runs. Its Stage 2 pre-check uses its own charter, so a small slice executes with no model call.
  - A child that is a candidate runs the Stage 3 pipeline on its own slice:
    - The activity modeller sees `YOUR SLICE` (its paths), the shared interfaces it provides or uses, and the files that are really there.
    - The drivers measure areas relative to its slice (`drivers.slice_base`: one level below the deepest folder its paths share, so `calc/add/` and `calc/mul/` are two parts inside a `calc` child).
    - The evaluator has the same rules, plus the hard limits from step 1 (depth left, units left, inside its own slice).
  - A child that unfolds becomes a parent with the same Unfolding: contracts first, its own registry, commitments, integration and spot checks. Its children's test folders nest inside its own (`tests/c1/c2/`).
  - The kernel's unfold limits also refuse a nested child whose paths leave its parent's slice.
  - Fake fixture `tests/stage4_fakes.py` `trio`: the root splits `calc/` | `words/`, and the calc child, from its own model, splits `calc/add/` | `calc/mul/`. The load threshold is lowered for the fake (test calibration; the rules are the real ones).
  - Tests: a child with a decoupled slice unfolds a second level, integrates, and the root's ledger books every call exactly once (conservation over 3 levels); a small slice executes without modelling; at max depth no unfold candidate passes ("depth left" is a hard rule).

- **Step 3:** variety control.
  - A parent's own LLM calls (registry, contract wording, interface decisions, renegotiation) read charters, contracts and numbers, never transcripts. Each logs `parent_context` (unit, depth, children, purpose, prompt tokens, engine tokens in).
  - What a parent keeps of a child's report is `report.compact`: capped fields, counts, a pointer, and only `subtree` counts from the child's `structure`, never grandchild reports.
  - The load meter has a per-parent view (`org_load.parents`).
  - Test, in the 3-level fake run: the root's prompts stay under a fixed bound (1500 tokens); the c1 report it keeps is under 3 KB with no grandchild ids; only the root and c1 (the two parents) log parent context.
  - The integration reviewer still reads the merged diff, which grows with the subtree. It is a fresh S3* agent, not the parent's context, but it is noted for step 10's numbers.
- **Fan-out (as asked):** steps 4–6 (subagent A, branch `s4-regulation`), step 7 (subagent B, `s4-functions`) and step 9 (design subagent, `s4-ui`) run in parallel worktrees off stage4. The functions-table read API (`kernel/functions.py`: `table_of`, `right`, `owner_for`, `add_unit`) was fixed first (1488dde), so A and B build against the same interface.

- **Step 4 (subagent A):** four alarm types (blocked, unsafe_action, goal_looks_wrong, budget_exhausted). They are raised by code (guards, ledger, failed children) or by a worker's structured `alarm` field. Routing goes through the functions table: `alarm_handling`, or `goal_change`, which goes to the human. Caps per unit survive a resume. A root goal_looks_wrong pauses the run for a human answer. Alarm counts are in the report.
- **Step 5 (subagent A):** S4 runs only on events: ≥ 2 audit failures, an interface rejected twice, a missing dependency, or a queued human requirement change. One Sonnet call returns a proposal and changes nothing; at most 2 proposals per unit per run (`roles/s4.md`, engines.yaml).
- **Step 6 (subagent A):** S5 checks in code whether a proposal stays inside the unit's authority (accepting_s4) and its charter's scope, budget and constraints. Goal changes and loosening go to the human. Every new or changed child charter (trims included) is checked against the original goal. Accepted proposals are applied as retry advice.
- **Step 7 (subagent B):** the functions table is built from structure plus the charters' decision rights. It is versioned in `functions.json` (under the root's escape watch) with `functions_table` events. `run_child` refuses a child before any money moves when its parent's creating_children right isn't decide (`guard_blocked` scope); interface requests from a unit with the never right are refused. TASCOI fields (actors, suppliers, owners, interveners) are optional on the Charter, filled by code, and covered by grounding.
- **Step 9 (design subagent):** the Regulation view (recursive org tree with each unit's unfold reason, alarms, S4/S5, the functions table and per-parent context charts) plus timeline rows. It is built against `stage4_recursive_run.json` (a fake 3-level run plus synthetic regulation events). Build OK, vitest 34/34.
- **Merge:** two small conflicts (imports in org.py; root functions row plus the S4 requirements hook in `after_charter`). Stage 3 test setups now give the run its original goal (S5 checks children against it).
- **demo-11** (subagent): ledger + importers/{bank, receipts} + reports, for the live second-level demo; hidden tests checked against a scratch reference (16/16).
- **Step 8:** `tests/test_failure_injection.py` covers the 8 injected failures on the fake engine:
  - same-file ownership refused by the S2 plan check;
  - a false success caught by the parent's spot check (report_mismatch, trust low; marked slow, 18 s);
  - a carve beyond the parent's money → no carve, budget_exhausted to the parent;
  - a missing dependency → one S4 proposal, an S5 accept;
  - writing outside the slice → kernel block plus unsafe_action to the parent;
  - a requirement change that changes the goal → S5 sends it to the human;
  - a grandchild over the depth or unit cap → kernel block, no money moves;
  - a flood of 50 alarms → 3 routed, none to the root.
  - Fix found here: alarms raised about a unit were routed to that same unit (every unit has decide on alarm_handling). Routing now starts at the raiser's parent; a unit's alarm_handling right means authority over alarms from below it.

## Audit fixes
- Nested stops cancel and kill only the stopping attempt's descendants. `cancel_propagated` names the scope.
- Human pauses block new engine calls and let active calls finish. Resume restores the accepted charter, merged files, and completed root tasks and children.
- Unfinished tasks and child attempts restart from the merged files. Interrupted checks resume at the saved audit round. Open questions in a charter draft still return to the charter writer.

## Audit fixes (regulation)

- Owners consume routed alarms in their decision loops. Budget alarms can move reserves or escalate, and unsafe-action and goal alarms always route.
- Parents arbitrate child S4 proposals and can transfer done checks, schedule a new child assignment, or change the live carve.
- `vsm require` and the run requirements API append to the inbox polled by S4.
- Charter wording maps to function rights. Carves, budget moves, and trims check authority, and a refused carve releases its admission slot.
- TASCOI records grounded constraints alongside assigned roles and upstream inputs.
