# Workbench UI v2: report

The whole workbench (`ui/web`) has been redesigned around what the system does in Stages 0–5. The spec is [`ui/DESIGN.md`](../ui/DESIGN.md), and the live component sheet is at `#/styleguide`. The style is Vercel/Geist-inspired: neutral greys with true black and white, one blue accent, hairline borders, flat cards, Geist Sans and Mono, light, dark and system themes, and a ⌘K palette. It was built by Claude Opus 5.5 subagents only: A (design system) first, then B, C and D in parallel.

## What changed

| Area | v1 | v2 |
|---|---|---|
| Navigation | Left sidebar with run history | Top bar: Overview · Runs · Tasks · Architecture, ⌘K palette, an attention bell (runs that need you or are running), light/dark/system, **New run**; keyboard shortcuts (`?` lists them) |
| Home | Runs list | **Overview**: spend, runs, hidden-test pass rate, median cost; *Needs attention* (answer or watch); recent runs with tree shape (mode · units · depth) |
| Runs | Simple list | Table with status/mode/task/date filters and search, all kept in the URL; sortable; running and needs-answer chips |
| Run page | 3 tabs (unit, timeline, canvas) + side pane | Header (goal, status, mode · depth · units, cost/budget meter, duration, model) + 7 tabs: **Overview · Organisation · Timeline · Decisions · Regulation · Deliverable · Raw** |
| Live runs | Answer form only | **Live bar**: Answer, **Add requirement** (`vsm require`), **Cancel** (new endpoint), and a "Paused at checkpoint" badge |
| Tasks | Gallery | Card grid with a detail sheet and *Run this task* |
| New run | Page | Dialog: goal or demo, engine/model, mode (auto/execute/delegate/**unfold**) with explanations, plant gap |
| Architecture | Doc | S1–S5 map card plus the doc at reading width; diagrams follow the theme |

**What each run tab holds:**
- **Overview:**
  - a "What happened" summary built in code, not by an LLM;
  - hidden tests and the audit result;
  - the final report;
  - the charter, with done-check sources highlighted;
  - questions and answers, invented scope, and mismatches;
  - a mini org tree.
- **Organisation:**
  - a tree or graph of units, with tasks as leaves for delegate units;
  - an inspector with Charter, TASCOI, Rights, Budget, Audit, Tasks and Interfaces;
  - the interface registry;
  - `[` / `]` to step between units.
- **Timeline:**
  - a list grouped by unit, with filters and an event drawer;
  - the canvas.
- **Decisions:** cards with who decided, the numbers, the rule and the outcome. They cover:
  - work mode and unfold candidates;
  - S2 interface proposals;
  - S4 → S5 rulings;
  - retries and renegotiations;
  - Stage 5 restructure chains (signal → diagnosis → checks → applied → rolled back) with version diffs;
  - human questions and answers.
- **Regulation:**
  - management : work ratio;
  - alarms;
  - a health matrix (units × 6 signals, with evidence);
  - load;
  - commitments;
  - spot checks;
  - the functions table by version;
  - org-graph versions and rollbacks.
- **Deliverable:** files, diff, tests, preview, and the zip.
- **Raw:** calls with their raw logs, the run header and permissions, guard blocks, and the event JSON.

## Backend (additive only)

- **`POST /api/runs/{id}/cancel`:** calls the kernel's existing `tree.cancel_all("human", reason)` through a registry of live run trees. It returns 409 if the run isn't running in this server process.
- **Run rows gain `units` and `depth`.** They are rebuildable with `vsm reindex`.
- **Run cost fix:** for unit runs, a run row's cost is now the ledger total for the whole tree, not only the root's own calls. For example, 830da318 was listed at $0.315 and is now $0.74, which matches the run header.
- **Client type:** `WorkMode` now includes `unfold`.

## Tests

- **vitest:** 104 passed (39 before). Every new page and tab has a test, using real-run fixtures in `src/fixtures/v2/`:
  - 830da318: Stage 4 unfold;
  - 2de459f0: Stage 2 delegate;
  - 534ae1ab: Stage 1 execute;
  - the runs, tasks and meta lists;
  - plus the Stage 5 fake-engine recording, for health and restructuring.
- **Build:** `npm run build` is clean.
- **Python:** the full suite passes (430).
- **Fixed on the way:** the v1 Timeline (and `Unfold`) crashed on 830da318 because `integration_round` had no `fix_units`. It is fixed and guarded across all fixtures.

## Screenshots (`docs/screenshots/ui-v2/`, light and dark)

| Page | Files |
|---|---|
| Style guide | `styleguide-{light,dark}.png` |
| Overview | `overview-*` |
| Runs | `runs-*` |
| Tasks | `tasks-*`, `tasks-sheet-*` |
| New run | `newrun-*`, `newrun-demo-*` |
| Architecture | `architecture-*` |
| Run · Overview | `run-overview-830da318-*`, `run-overview-stage5-restructure-*` |
| Run · Organisation | `run-organisation-830da318-*`, `run-organisation-stage5-restructure-*` |
| Run · Timeline | `run-timeline-list-*`, `run-timeline-canvas-*` |
| Run · Decisions | `run-decisions-830da318-*`, `run-decisions-stage5-restructure-*` |
| Run · Regulation | `run-regulation-830da318-*`, `run-regulation-stage5-*` |
| Run · Deliverable | `run-deliverable-diff-*` |
| Run · Raw | `run-raw-830da318-*` |
| Live bar | `run-livebar-running-*` (a mocked running state) |

![Overview](screenshots/ui-v2/overview-light.png)
![Decisions: a rolled-back restructure](screenshots/ui-v2/run-decisions-stage5-restructure-dark.png)

## Known limits

- **Cancel only reaches runs this server started.** Runs started from the terminal answer with 409. There is no human pause/resume, because the kernel has none; the UI only shows pauses the system makes itself at checkpoints.
- **A run that died without logging an outcome still shows "Running".** For example, 7ae1c320. The index can't yet tell a dead run from a live one. The Stage 5 fake recording shows "Running" for the same reason.
- **The Graph view doesn't draw before/after org graphs.** Version diffs are on the Decisions cards and in Regulation.
- **Timeline paging splits groups.** It pages by 400 events before grouping, so a unit's group can be split across "Show more".
- **Overview polls live spend.** It fetches the detail of up to 3 running runs every 10 seconds.
- **The JS bundle is large.** Vite warns about chunk size because of mermaid and xyflow. This was already true before.
- **v1 components are still in the tree.** `UnitView`, `Unfold`, `Delegation`, `Canvas`, `Regulation` and `DeliverablePane` remain, because older tests and some new views still use them. They can be removed in a cleanup pass.
