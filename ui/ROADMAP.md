# Workbench UI roadmap

**Standing rule: a stage is not done until its features are visible in the UI.**

The UI reads only the common event schema (`log/events.py`) and the SQLite index (`log/store.py`).
New event types render as generic rows the moment they appear, and events carrying `unit_id` / `parent_unit_id`
are grouped by unit automatically. So every stage below starts out visible, and its custom views come after that.

| Stage | Adds to the UI | Where |
|---|---|---|
| **0** (done) | Runs list (filter, search), run page (header + versions, timeline and run summary), live view over SSE, New run, task gallery | Runs, Tasks |
| **1** (done) | Free-text goals and optional demos in a single unit, grounded charter and removals, human questions and answers, per-call timelines and raw logs, audit rounds, guard blocks, budget, report and mismatch warnings, event-driven canvas, persistent Deliverable pane with sandboxed web preview, direct links and ZIP download | Runs, New run, Unit, Timeline and Canvas |
| **2** (done) | Auto, execute or delegate mode. Task DAG with packets, checks, merged files and history. Worker lanes, S2 interfaces and decisions, ownership blocks, merge conflicts and management load. | New run, Canvas, Unit |
| **3** (next) — child units and VIPLAN unfold | **Organization tree** with React Flow (system in focus → recursion levels → units); **the unfold decision**, with the candidates considered and the reasons for the choice; **interface registry** (who talks to whom, through what channel) | **Organization** section (enabled) |
| **4**: full recursion, S2–S5 | **Recursion depth** indicator; **alarms panel** (algedonic signals, escalations); **S4 proposals and S5 rulings** as a decision log; **management-to-work token ratio** | Organization, plus an alarms badge in the nav |
| **5**: restructuring | **Health signals per unit** (variety balance, overruns, failure rates); **restructuring history** with **before/after org graphs** and **rollbacks** | **Health** section (enabled) |
| **6**: learning | **Experience records**, and the **similar past runs used for a decision** (shown next to the decision that used them) | **Learning** section (enabled) |

At the user’s request, Stage 1 removed plain mode from New run. Existing Stage 0 runs still replay in Timeline. Custom goals use the unit audit without hidden acceptance tests.

## Canvas by stage

| Stage | Nodes and relationships |
|---|---|
| 1 | Unit container, charter, work call, audit with review, retry edge, guard block, report and generic events. Work and Organization show the same unit at different levels of detail. |
| 2 | Tasks inside the unit, dependency edges and a task inspector. Worker lanes appear on Unit. |
| 3 | Nested units and interfaces |
| 4 | Alarm, S4 proposal and S5 ruling nodes |
| 5 | Before and after graphs for restructuring |
| 6 | Links to experience records |

## How to add a view (keep it boring)

1. Emit the new events first (`EventLog.ours(...)` or an adapter translation). They show up as generic rows immediately.
2. Give the event type a custom row or detail in `ui/web/src/components/Timeline.tsx`, and add it to `KNOWN_TYPES` in
   `ui/web/src/lib/timeline.ts`.
3. If a view needs aggregated data, add a column or table to `log/store.py` (rebuildable by `vsm reindex`) and one
   read-only endpoint in `ui/server/app.py`. Don't parse engine-specific formats in the UI.
4. Enable the nav section in `App.tsx` (`NAV`), and add a backend test and a frontend test for it.
