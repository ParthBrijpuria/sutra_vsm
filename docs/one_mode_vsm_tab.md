# One mode, part B1: the VSM tab

The run page now opens on a new first tab, **VSM**. It draws each unit as Beer's Viable System
Model, built from the run's real events. You zoom into a child unit to see its own VSM. All code
is in `ui/web/src/run/vsm/`.

![zoom](screenshots/one-mode/vsm-zoom.gif)

## What is drawn

| Box | Source events | Notes |
|---|---|---|
| **S5 Identity** | `charter_set`, `functions_table`, `s5_decision`, `unit_choice_checked` | Shows the goal (for a child, its title). Hover shows TASCOI when the charter has it. |
| **S4 Intelligence** | `diagnosis`, `requirement_received`, `s4_proposal`, `s4_triggered`, `s4_scan` | Dashed lines run to the "outside & future" oval. |
| **S3 Control** | `budget_*`, `health_signal`, `unit_report` | Budget bar (spent of budget) and health. A child's health signal counts against the parent's S3. |
| **S3\* Audit** | `audit_verdict`, `spot_check`, `report_mismatch`, `review_findings`, `tests_checked` | A teal bus with one branch to each S1. A branch is solid once that S1 has been audited. |
| **S2 Coordination** | `plan_accepted`, `interface_*`, `registry_version`, `merge_done` | A yellow rail with an arrow to each S1's local management box. An arrow is solid once that S1 was coordinated (merged or planned). |
| **S1** | `unit_created`, `task_*`, `child_report`, `orggraph_version`, `restructure_*` | One row per task or child: environment oval (owned paths), the operation circle, and local management (status, cost). |
| **Algedonic loop** | `alarm_raised`, `alarm_resolved` | Red dashed loop. Open alarms pulse. |

An S1 circle is drawn in one of four ways:
- A **child unit** shows a live miniature of its own VSM.
- A **task** is filled with its status colour.
- A unit that **worked itself** has one S1 (worker).
- A unit that **has not chosen yet** shows a pending S1.

### S4 and the outside world (future `s4_scan`)

No kernel event yet says that S4 looked at the outside world, so the oval is greyed out and
labelled "not monitored yet". The model already handles a future event:

```json
{"type": "s4_scan", "src": "ours", "data": {"unit_id": "u-…", "summary": "…"}}
```

This sets `systems.s4.scanned = true`, which draws the S4 lines and the oval as live. The event
is also a replay step.

### The unit's choice

**New runs.** The choice comes from `unit_choice` and `unit_choice_checked`, using
`choicesFromContract` in `choice.ts`. It handles:
- several attempts;
- refusals, with the reason;
- `next: "fallback"`;
- a kernel fallback;
- mid-work choices made by a task, such as a task that divides (promoted to a child unit).

**Older runs.** The choice is derived by `choiceFromLegacy`:
- `unfold_decision` gives divide, with its reason.
- `work_mode_chosen` gives hand out, ask one worker, or work myself.
- A refusal is parsed from "asked for X, but …".

**Stage 1 runs** have no decision events, so they are shown as "work myself".

The UI never uses the word "mode".

## Model API (pure, tested)

```ts
import { buildVsm } from "./run/vsm/model";
const model = buildVsm(events, cut?);   // fold the first `cut` events (default: all)
// model: VsmModel {
//   rootId, units: Map<id, VsmUnit>, order /* depth-first */, alarms,
//   lastSeq, count, finished
// }
// VsmUnit: { id, parent, depth, title, goal, status, owns, children,
//            tasks, s1: S1Item[], systems: { s5, s4, s3, s3x, s2 }, choices: UnitChoice[] }
```

The rest of the API:
- **`model.ts` helpers:** `pathTo`, `treeDepth`, `alarmsAt`, `eventOwner`, `eventBox`, `boxEvents` (the events behind a box, for the side sheet) and `boxTag`.
- **`caption.ts`:** `buildCaption(model, unitId)` gives the plain-English line above the diagram.
- **`layout.ts`:** `layoutLevel(n, {expanded, max})` gives box and row geometry on an 800-wide plate. It also provides `fitTransform`, `innerTransform`, `compose`, `invert`, and `lodFor` (full / mini / dot).
- **`zoom.ts`:** `zoomReducer(model)` is the zoom state machine, with actions select / enter / exit / esc / jump / sync / done. It also provides `breadcrumbs` and `unitParam`.
- **`summary.ts`:** tooltip text.

Live and replay use the same fold. Live folds all events; replay folds `cutForStep(k)` events.

## Replay step filter (`steps.ts`)

A **step** is an event with `src === "ours"` whose type is in `STEP_TYPES`. These are the
structural and decision events:
- unit, orggraph and restructure events;
- choice events;
- S5, S4, S3, S3\* and S2 events;
- task start, finish and rework; child and unit reports; integration rounds;
- alarms;
- `run_finished`.

Calls, streams, tool use and other noise are not steps.

How the steps map to the view:
- "Step k of K" folds every event up to step k.
- Step 0 shows nothing.
- Step K folds **all** events, so trailing costs still count.
- The segmented bar has at most 48 segments.
- A live run follows the tail unless the user has moved the replay. Pressing the "latest" button resumes following.

## Interaction

- **Click an S1** to select it. **Double-click**, **Zoom in**, or wheel/pinch past the threshold enters it.
- **Zoom out**, **Esc** or a breadcrumb leaves it. Esc first clears the selection.
- The URL keeps `?unit=<id>`, so deep links work.
- **Zoom animation.** A semantic zoom (scale and translate on SVG groups, with a crossfade) takes 380 ms. It is skipped under `prefers-reduced-motion`.
- **Pan and zoom** with d3-zoom (wheel, drag, and the Fit button).
- **Level n of N** is shown, and a minimap appears when the tree has depth ≥ 2.
- **Hover** shows a tooltip. **Click** opens a side sheet listing the events behind the box; each one expands to `EventDetail`.
- **Large and empty levels:**
  - More than 7 S1s show a "+n more" stack.
  - Units 3 or more levels below the current one are drawn as a dot.
  - No events shows a skeleton.

## Fixtures

Adding a fixture takes **one line** in `ui/web/src/fixtures/v2/vsm_fixtures.ts`:

```ts
"my run": myRun as unknown as RunDetail,
```

Every model, step, layout and caption test in `src/run/vsm/vsm.test.ts` then runs over it.

The fixture files:
- `fixtures/v2/goal_handout_62fd9a8d.json` is a real run. It is sanitised by `scripts/make_one_mode_fixtures.py`, which removes home paths, emails and names.
- `fixtures/v2/contract-sample/contract_sample_830da318.json` is the **contract sample**. It is the 830da318 unfold run with the new events added:
  - a root `unit_choice` refused (disjoint ownership) and then re-chosen;
  - child choices;
  - a c1 alarm resolved by the root;
  - a mid-work divide by c2's T3, promoted to `u-830da318.c2.t3`.

  Its header has `contract_sample: true`, which the tab shows as a badge.

## Screenshots

To regenerate them, run from `ui/web` after `npm run build`:

```sh
PLAYWRIGHT_CORE=<path to playwright-core> CHROME=<path to chrome.exe> node scripts/vsm_screenshots.mjs
```

The script works like this:
- It serves `dist/` and a mocked `/api` on a random port. It refuses port 8787.
- It launches its own headless Chromium.
- It writes `docs/screenshots/one-mode/vsm-*.png` (light and dark), the zoom frames `vsm-zoom-01..07.png`, and `vsm-zoom-timing.json`.
- `vsm-zoom.gif` is made from the frames with Pillow.

## Open issues

- `lib/stag.ts` maps `s5_decision`, `s4_proposal`, `s4_triggered`, `s4_scan`, `unit_started` and `unit_finished` to "none". The tab patches this locally with `EXTRA_TAG` in `model.ts`. Moving these mappings into `stag.ts` would fix it for every tab.
- Zoom timing was measured headless with software rendering: 380–430 ms per transition at 30–40 fps. Real GPUs should hold 60 fps, because only transforms and opacity animate.
- The promoted-unit ids in the contract sample (`<parent>.t<n>`) are a guess until the kernel (A3) emits them.
