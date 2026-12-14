# Stage 4 plan: full recursion with VSM regulation

Brief: `stage4_brief.md` (outside the repo). It builds on Stage 3 (`kernel/org.py`, `kernel/child.py`, `kernel/mode.py`).

## Modules

| Module | What |
|---|---|
| `kernel/tree.py` (new) | `RunTree`, one per run, shared by every unit's Ctx. It holds the caps (`max_depth`, `max_units`, `max_live_units` from engines.yaml `recursion:`), the live units (for cancel and kill at every depth), the run-wide org graph, the original user goal, alarms, S4 counts and the functions table. |
| `kernel/child.py` | The depth check becomes `tree.max_depth`, plus the unit and live caps. `may_unfold = depth < max_depth`. The strictly-smaller check (already against the unit's own parent) runs at every depth. |
| `kernel/org.py` | A nested `Unfolding` uses the run-wide org graph and takes over the child's box watch (like a delegating child). `stop_all` → `tree.cancel_all` (every depth). |
| `kernel/mode.py` | The evaluator gets `depth_left` and `units_left` as hard limits. A child's Stage 2 pre-check uses its own charter, not the task's size. |
| `kernel/activities.py` | A child's modeller prompt shows its real environment: owned files, its tests, the registry interfaces it provides and uses. |
| `kernel/report.py` | `compact(report)`: what a parent reads (capped fields, counts, pointers; never grandchild reports). |
| `kernel/alarms.py` (new) | Four alarm types, raised by code or by a worker's structured `alarm` field; routed by the functions table; rate-limited per unit. |
| `kernel/s4.py` (new) | Event-triggered S4: one Sonnet call per trigger that returns a proposal, bounded per unit. |
| `kernel/s5.py` (new) | Arbitration by rules on the charter (scope, budget, decision rights, constraints, goal). An LLM call only for a real conflict; the human for goal changes or loosening. It also checks every new charter against the original goal. |
| `kernel/functions.py` (new) | The functions table per run, versioned (`functions.json`), built from the charters' decision rights. |
| `kernel/charter.py` | TASCOI fields (`actors`, `suppliers`, `owners`, `interveners`), filled by code, plus a grounding check. |

## Events (fixed in step 1)

| Event | Data |
|---|---|
| `unit_created` | + `depth`, `path` (unit ids root → unit) |
| `guard_blocked` | `kind` = depth \| units \| budget \| scope (plus the Stage 2–3 kinds) |
| `cancel_propagated` | `by`, `reason`, `units` (every live unit stopped), `killed` (processes) |
| `parent_context` | `unit_id`, `depth`, `children`, `purpose`, `prompt_tokens` (estimated), `tokens_in` (engine) |
| `alarm_raised` | `alarm_id`, `type` (blocked \| unsafe_action \| goal_looks_wrong \| budget_exhausted), `unit_id`, `source` (code \| worker), `text`, `suppressed` |
| `alarm_routed` | `alarm_id`, `to_unit` (or `human`), `level`, `rule` (the functions-table row) |
| `alarm_resolved` | `alarm_id`, `by`, `action` |
| `s4_triggered` | `unit_id`, `trigger` (audit_failures \| proposal_rejected \| missing_dependency \| requirement_change), `events` |
| `s4_proposal` | `unit_id`, `action` (change_approach \| rescope \| resplit \| ask_human), `why`, `details`, `n` |
| `s5_decision` | `unit_id`, `subject` (proposal \| charter), `decision` (accept \| refuse \| human), `rule`, `detail` |
| `functions_table` | `version`, `rows` |

## Tests

- `test_recursion.py`: guards (depth, units, nested carve, cancel at the root kills grandchildren, conservation over 3 levels), lazy recursion (a decoupled slice unfolds, a small one executes, max depth never gets an unfold candidate), and variety (the root's context stays flat as the tree grows).
- `test_alarms.py`, `test_s4_s5.py`, `test_functions.py`: steps 4–7.
- `test_failure_injection.py`: the eight scenarios from step 8, fake engine, in the default run.

## Order

0. Plan. Stage 3 leftovers are already closed: the stall timer, the report_mismatch assertion and the UI branch were all merged in 9f81fc9 / ce09ff0.
1. Guards and the run tree.
2. Lazy recursion.
3. Variety.
4. Alarms.
5. S4.
6. S5.
7. Functions table and TASCOI.
8. Failure-injection suite.
9. UI (design subagent, against a fake-engine fixture from a 3-level run).
10. Live demos and the report.
