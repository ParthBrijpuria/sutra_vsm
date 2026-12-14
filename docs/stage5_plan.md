# Stage 5 plan: restructuring during the run

Builds on Stage 4 as closed (9577756). The full suite on main before step 2: 350 passed.

## Modules
- `kernel/orggraph.py` (step 1):
  - structural versions: `apply(op, reason, approved_by, mutate)` → one new version, and `restore(version)` (rollback);
  - `history` carries {version, parent_version, op, reason, approved_by, snapshot}, and `orggraph_version` events carry `op/reason/approved_by/parent_version/diff`;
  - the history is saved in orggraph.json.
- `kernel/restructure.py` (step 1): the operation API.
  - `split`, `merge`, `recharter`, `reassign` and `adjust_rights` return a pure `Plan`: moves {kind, item, from, to}, added/removed units, charter, rights, affected units.
  - `apply_to_graph(og, plan, approved_by)` is the org-graph part, called only by the protocol.
- `kernel/checkpoint.py` (step 1):
  - `pause(ctx, reason)` blocks the unit's and its descendants' new calls (no kill) and waits for in-flight calls; then it saves the task graph, workspace manifest, ledger and registry version under run_dir/checkpoints/;
  - `resume(ctx, cp)` returns lost files;
  - Ctx.call goes through `checkpoint.admit_call` / `call_done`.
- `kernel/health.py` (A, step 2): signals from the event log per unit, thresholds in engines.yaml `health:`.
- `kernel/diagnosis.py` (A, step 3): one S4 Sonnet call per signal batch, either non_structural with a local fix or structural with a plan.
- `kernel/protocol.py` (B, steps 4-5): validate → pause → transfer → registry/channels → version → resume → measure → rollback.
- `kernel/oscillation.py` (C, step 6): cooldown, run restructuring budget, no split↔merge flip-flop.
- Who decides (C, step 7): S4 → S3 (affordability, running work) → S5 (charter, original goal; human for goal changes) → protocol. In-rights changes are decided by the unit itself.

## Events (fixed in step 1)
`health_signal`, `diagnosis`, `restructure_proposed`, `restructure_checked`, `restructure_applied`,
`restructure_rolled_back`, `unit_paused`, `unit_resumed`; `orggraph_version` gains `op, reason, approved_by, parent_version, diff`.

## Tests (only those the brief names)
- step 1: `tests/test_restructure_api.py`;
- step 2/3: `tests/test_health.py`;
- steps 4-5: `tests/test_protocol.py`;
- steps 6-7: `tests/test_restructure_policy.py`;
- step 9: `tests/test_stage5_scenarios.py`.

Contract addition (from the UI subagent): every `Plan` has an `id`. All `restructure_*` events and `diagnosis` (when
it proposes) carry `plan_id`, so the UI links one decision chain without guessing by unit and op.
