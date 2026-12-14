# Stage 3 plan: one level of unfolding

The full brief is in the chat (stage3_brief.md). This page covers modules, events, files and tests. Smallest version that meets the brief.

## Flow (root unit)

1. **Charter** (Stage 1) → **mode** (`kernel/mode.py`, now the unfold evaluator).
2. In auto mode, small jobs stay as execute (no extra call). A logged `unfold_decision` says why.
3. Big jobs, or `--mode unfold`, go through these steps:
   - activity modeller (Sonnet) → `activities.json` (step 2);
   - drivers: code numbers plus one Haiku labelling call → `drivers.json` (step 3);
   - evaluator: candidates execute / delegate / 1–2 unfold groupings, scored in code → `unfold_decision` (step 4).
4. The evaluator picks one of three paths:
   - **execute**: Stage 1.
   - **delegate**: Stage 2 (the planner, then `Delegation`).
   - **unfold** (`kernel/org.py` `Unfolding`):
     - Child charters: code builds them, one Sonnet call writes the wording (step 5).
     - Interface registry: one Sonnet call, validated by code → `interfaces/registry.json`, versioned (step 5).
     - Children run in parallel threads. Each child is a Stage 2 unit (`kernel/child.py`) with:
       - a budget carved from the parent ledger;
       - its own sandbox, a copy of parent work at its start;
       - its owned paths;
       - `may_unfold=False` (step 6).
     - The commitments tracker polls progress vs spend. Drift → one renegotiation call per child (step 6).
     - A failed child: retry once with a narrowed charter, else the unit fails.
     - Integration (step 7):
       - copy-back of each child's owned files under the parent manifest (EscapeWatch);
       - the parent audit; failures → a fix run of the owning child, ≤ 2 rounds;
       - spot checks: re-run each child's tests from scratch and compare with its report;
       - the report's `structure` section; the load meter per unit.

## Modules

| Module | Role |
|---|---|
| `kernel/orggraph.py` | `OrgGraph`: units, parent, charter, budget (carved/spent/returned), owns, status, trust, channels. Versioned `orggraph.json`. |
| `kernel/child.py` | `run_child()`: the child Ctx, carve/return, slice permissions, depth limit, cancellation, child report. |
| `kernel/activities.py` | Activity model, prompt, validation (acyclic, covers every done check, traced to the goal), one repair. |
| `kernel/drivers.py` | Coupling, environment (code), labels (Haiku), `drivers.json`. |
| `kernel/mode.py` | Execute/delegate rule (Stage 2) + the unfold evaluator: candidates, rules, net benefit, choice. |
| `kernel/contracts.py` | Child charters (code + wording call), the interface registry (call + code validation), proposals. |
| `kernel/org.py` | `Unfolding`: runs the children, commitments, renegotiation, failure handling, integration, spot checks, structure. |

Shared plumbing changes:
- `Ctx` gains `depth`, `parent_unit_id`, `owns`, `may_unfold`, `slots` (a global worker cap), `cancel` and `escalate`.
- `EventLog.for_unit()` stamps child events with the child's unit_id.
- `fold_unit` folds one unit, and adds `children` (each child folded) and `org` (the Stage 3 sections).

## Events (fixed in step 1; the UI builds against them)

| Event | Data |
|---|---|
| `unit_created` | unit_id, parent_unit_id, depth, charter, owns, budget |
| `unit_status` | unit_id, status, detail |
| `budget_carved` / `budget_returned` | unit_id, usd, turns (returned: spent, returned) |
| `orggraph_version` | version, orggraph |
| `activities_proposed` / `activities_accepted` | round, activities, errors |
| `drivers_set` | drivers, coupling |
| `unfold_decision` | candidates (each with rules, terms and score), chosen, reason, inputs |
| `registry_version` | version, interfaces, reason |
| `interface_notified` | interface, version, units |
| `commitment_sample` | unit_id, progress, spend, drift |
| `renegotiation` | unit_id, action, usd, reason, from |
| `child_report` | unit_id, status, report summary |
| `spot_check` | unit_id, passed, detail, claimed |

Reused events: `interface_proposed`, `interface_decided`, `report_mismatch`, `guard_blocked` (new kinds `depth`, `slice`), `integration_round`.

## Files per run

`var/runs/<id>/`:
- `activities.json`, `drivers.json`, `orggraph.json`;
- `interfaces/registry.json`;
- `children/<cid>/` with `charter.json`, `taskgraph.json` and the child's report.

## Tests (fake engine)

| Step | Tests |
|---|---|
| 1 | carve/return arithmetic; a child can't overspend; a child can't write outside its slice; a child can't unfold; cancellation propagates |
| 2 | cycles, uncovered done checks and untraced activities are caught; one repair |
| 3 | coupling and environment numbers on fixtures |
| 4 | small → execute; medium → delegate; large and loose → unfold; large and coupled → not unfold; a hard-limit breaker is never chosen |
| 5 | a missing interface for a cross edge is caught; a child editing the registry is blocked; a proposal flows and siblings are notified |
| 6 | drift → exactly one renegotiation; budget moves keep the ledger consistent; a failing child is handled within the bound |
| 7 | integration fix routed to the owning child; a spot-check mismatch is logged |
| 9 | a child's code writing into a sibling's slice is caught; a forced bad split is rejected; budget conservation |
