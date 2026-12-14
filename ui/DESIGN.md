# Workbench v2: design

The Sutra workbench, redesigned around what the kernel can do in Stages 0–5. It is a developer tool, but it should be calm, minimal and easy to use. Its feel comes from Vercel's dashboard and the Geist language. We take the feel only, not their logos or assets.

**Principles**

1. **Show what happened first, details on demand.** Every page opens with one plain sentence or number, and the evidence sits one click below it.
2. **Every kernel feature is reachable.** Nothing is dropped from v1; it is regrouped. Stage 6 (Learning) stays hidden until it exists.
3. **Quiet by default.** Use greys and hairlines. Colour appears only when it carries meaning: status, a diff, or a single accent for focus and links.
4. **Same data contracts.** The UI reads the same `/api/*` endpoints and event schema. New endpoints are added only where a feature is truly missing (see §6).

---

## 1. Tokens

All tokens are CSS custom properties in `src/ui/tokens.css`, keyed on `:root[data-theme="light"|"dark"]`. Components use tokens only, never raw hex values.

### Colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#ffffff` | `#000000` | page |
| `--bg-subtle` | `#fafafa` | `#0a0a0a` | sunken areas, table header, code |
| `--surface` | `#ffffff` | `#0a0a0a` | cards, popovers |
| `--surface-hover` | `#f5f5f5` | `#111111` | row/item hover |
| `--border` | `#ebebeb` | `#1f1f1f` | hairlines (1px) |
| `--border-strong` | `#d4d4d4` | `#333333` | card hover, inputs |
| `--fg` | `#0a0a0a` | `#ededed` | primary text |
| `--fg-muted` | `#666666` | `#a1a1a1` | secondary text |
| `--fg-faint` | `#8f8f8f` | `#6b6b6b` | hints, placeholders, axis labels |
| `--accent` | `#0070f3` | `#3291ff` | focus ring, links, selected-tab underline, live pulse, used rarely |
| `--ok` / `--ok-bg` | `#0a7c42` / `#e8f7ee` | `#3ecf8e` / `#0b2a1a` | passed, done |
| `--warn` / `--warn-bg` | `#a35200` / `#fff4e5` | `#f5a623` / `#2b1d05` | needs human, over budget, mismatch |
| `--err` / `--err-bg` | `#d93036` / `#fdecec` | `#ff6166` / `#2d0e0f` | failed, refused, rolled back |
| `--add` / `--del` | `#0a7c42` / `#d93036` | `#3ecf8e` / `#ff6166` | diff lines (with `*-bg` tints) |

The primary button is `--fg` on `--bg`, inverted per theme, as on Vercel. The accent is never a fill for large areas.

Each run status maps to exactly one of four tones, in `statusTone()`:

| Tone | Statuses |
|---|---|
| ok | `done`, `ok`, `passed` |
| warn | `needs_human`, `over_budget`, `out_of_turns`, `bad_answer`, `usage_limited` |
| err | `failed`, `timed_out`, `auth_error`, `infra_error`, `cancelled` |
| live | `running`, null (accent, with a pulse) |

### Type

- **Fonts:** Geist Sans and Geist Mono, self-hosted from the `geist` npm package (OFL). Fallbacks: `system-ui` and `ui-monospace`.
- **Scale:**

  | Size | Use |
  |---|---|
  | 12 | caption, badge, table meta |
  | 13 | body, default |
  | 14 | emphasised body, inputs |
  | 16 | section title |
  | 20 | page title |
  | 24 | run goal |
  | 32 | KPI number |

- **Weights:** 400 and 500, and 600 for titles only.
- **Spacing:** headings use `letter-spacing: -0.01em` at 20px and above.
- **Monospace is used for:** ids, costs, tokens, durations, file paths, code, versions and numbers in tables. Tabular numerals (`font-variant-numeric: tabular-nums`) everywhere numbers line up.

### Space, radius, elevation, motion

- **Space:** a 4px grid (`--s-1`=4 … `--s-12`=48). Page gutter 24px (16px under 720px). Content max width 1200px, except the full-bleed run tabs Organisation and Timeline.
- **Radius:** `--r-sm` 6px (buttons, inputs, badges), `--r-md` 8px (cards, popovers), `--r-full` for dots and avatars.
- **Elevation:** none on cards. `--shadow-pop` applies only to popovers, the ⌘K palette, toasts and menus: `0 4px 12px rgba(0,0,0,.08)` light, and `0 0 0 1px var(--border), 0 8px 24px rgba(0,0,0,.6)` dark.
- **Focus:** `0 0 0 2px var(--bg), 0 0 0 4px var(--accent)` on `:focus-visible`, the same on every interactive element.
- **Motion:** 150ms `cubic-bezier(.2,0,0,1)` for hover, border and colour changes. Popovers fade and scale from 98% over 120ms. Nothing loops except the live pulse and skeleton shimmer, and all motion stops under `prefers-reduced-motion`.

---

## 2. Components (`src/ui/`)

Every component is small, typed, and exported from `src/ui/index.ts`. The `/styleguide` page shows every one of them in both themes.

| Component | Notes |
|---|---|
| `Button` | `variant`: primary (solid fg), secondary (bordered), ghost, danger. `size`: sm 28px, md 32px. Supports `loading`, an icon slot and `kbd` hint. |
| `IconButton` | Square ghost button. Its tooltip is required (it doubles as the aria-label). |
| `Badge` | Neutral, ok, warn, err or live. Small caps 12px, 20px tall. |
| `StatusBadge` | `status` → tone and plain label ("Needs your answer", "Over budget", …), with a dot. |
| `Dot` | 8px status dot. `live` pulses. |
| `Card` | Flat, 1px border, 8px radius. Hover darkens only the border. Optional `href` makes the whole card a link. |
| `Stat` | KPI: label (12, muted), value (32, mono), optional delta or sub-line. |
| `Table` | Sticky header on `--bg-subtle`, hairline rows, hover row, sortable columns, mono numeric cells, row as link. Shows `Skeleton` rows while loading. |
| `Tabs` | Underline tabs (Vercel), with an accent 2px underline on the selected tab and optional counts. Each tab is routed: `href`, not state. |
| `Segmented` | Small segmented control for view toggles (List / Canvas, Tree / Graph). |
| `Input`, `SearchInput`, `Select`, `Textarea` | 32px, bordered, focus ring. `SearchInput` has a ⌘K hint where relevant. |
| `Tooltip` | Hover/focus, 300ms delay, mono for exact values. |
| `RelTime` | "3m ago", with the exact local time and ISO string in the tooltip. Updates every 30s. |
| `Money`, `Duration`, `Tokens`, `Id` | Formatting atoms. `Id` is mono, truncated to 8 characters, and copies on click with a toast. |
| `Meter` | Spent against budget: a thin 4px bar plus mono "$0.31 / $1.00". It turns warn above 90% and err above 100%. |
| `KeyValue` | Two-column definition list for inspectors. |
| `Section` | Title, optional description and right-side actions, then children. Spacing is consistent. |
| `EmptyState` | Icon, one line, at most one action. Quiet. |
| `Skeleton` | Shimmer block. Pages render a skeleton of their own layout while loading. |
| `Callout` | Info, warn or err strip with an icon, for questions, refusals and errors. |
| `Toast` | Bottom-right stack, auto-dismissed after 4s. `toast()` helper. |
| `Dialog` / `Sheet` | Centred dialog (New run, confirm cancel) and a right-side sheet (unit inspector on narrow screens). Focus is trapped and Esc closes. |
| `CommandPalette` | ⌘K / Ctrl+K. Groups: Pages, Runs (searches the runs list), Actions (New run, theme), and Run tabs when on a run page. Arrow keys, Enter and Esc work. |
| `Kbd` | Key-cap hint. |
| `CodeBlock`, `DiffView` | Mono, `--bg-subtle`, line numbers, add/del tints. `DiffView` is reused from the v1 diff rendering. |
| `TreeView` | Indented org tree with expand/collapse, status dot, mode tag and mini meter per node. Selecting a node opens the inspector. |
| `Icon` | `lucide-react` icons at 16px with a 1.5 stroke. No other icon sets. |

**Shell (`src/ui/shell/`)**
- **Top bar, 56px, hairline bottom border:**
  - left: the Sutra mark, then nav tabs (Overview · Runs · Tasks · Architecture);
  - right:
    - a ⌘K search button;
    - an alarms bell with a count of runs that need you (`needs_human`) or are running;
    - the theme toggle (light / dark / system);
    - the primary **New run** button.
- **Small screens:** under 720px the nav collapses into a menu sheet.
- **No left sidebar:** v1's run history sidebar becomes the Runs page and the ⌘K palette.

---

## 3. Page map and routes

The hash router is kept. All v1 URLs keep working: `#/runs/<id>/unit` → overview, `#/runs/<id>/canvas` → timeline with the canvas view.

| Route | Page | Feature source (v1 → v2) |
|---|---|---|
| `#/` | **Overview** | new: KPIs, needs-attention, recent runs |
| `#/runs` | **Runs** | RunsPage + v1 history sidebar |
| `#/runs/<id>` → `/overview` | Run · **Overview** | Run summary, report, hidden tests, charter, questions/answers, mini org tree |
| `#/runs/<id>/organisation` | Run · **Organisation** | Unfold (org tree, children, trust, carves), task DAG + task inspector (delegate), UnitView charter/TASCOI/rights/audit per unit, interface registry, Delegation lanes |
| `#/runs/<id>/timeline` | Run · **Timeline** | Timeline (grouped by unit, filters), Canvas (event graph) as a view toggle |
| `#/runs/<id>/decisions` | Run · **Decisions** | work-mode decision, unfold candidates + rules + terms, S2 interface proposals, S4 proposals, S5 rulings, renegotiations, restructuring decision chains |
| `#/runs/<id>/regulation` | Run · **Regulation** | alarms, functions table, load meter, management-to-work ratio, commitments chart, spot checks, health signals, org-graph versions + rollbacks |
| `#/runs/<id>/deliverable` | Run · **Deliverable** | DeliverablePane (files, web preview, zip), diff, tests |
| `#/runs/<id>/raw` | Run · **Raw** | calls table (purpose, VSM role, model, cost, turns, status), raw log per call, header/permissions, guard blocks |
| `#/new`, `#/new/<task>` | **New run** dialog over the current page | NewRunDialog |
| `#/tasks` | **Tasks** | TasksPage gallery + task detail sheet |
| `#/architecture`, `#/source/<path>` | **Architecture**, source viewer | ArchitecturePage, SourcePage |
| `#/styleguide` | **Style guide** | new, not in the nav; reachable from ⌘K |

Run tabs show only when they have something to show. Organisation, Timeline, Deliverable and Raw always show. Decisions shows when there is any decision, which is always true for unit runs. Regulation shows for unit runs. A tab with no data in a section shows a one-line empty state; it never disappears mid-session.

**Live runs** use the same run page, with the following:
- a live state in the header: a pulse, "Running · 3m", and spend ticking up;
- a sticky **live bar** above the tabs, with:
  - **Answer** when `needs_human` (inline textarea → `POST /answer`);
  - **Add requirement** (`POST /requirements`, the `vsm require` path);
  - **Cancel** (confirm dialog → `POST /cancel`, see §6);
- new events stream into every tab over SSE, as in v1;
- pauses from the safe-change protocol (`unit_paused`/`unit_resumed`) appear as a "paused at checkpoint" badge on the unit. There is no human pause control, because the kernel has none.

---

## 4. Wireframes

### 4.1 Shell + Overview (`#/`)

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ ≋ Sutra   Overview  Runs  Tasks  Architecture            [⌘K Search]  🔔2  ◐  [New run]│
├──────────────────────────────────────────────────────────────────────────────────────┤
│  Overview                                                                            │
│  Local workbench · Stages 0–5                                                        │
│                                                                                      │
│  ┌ Spend (30d) ─┐ ┌ Runs ───────┐ ┌ Hidden-test pass ┐ ┌ Median cost ┐               │
│  │ $4.82        │ │ 41          │ │ 87%   (26/30)    │ │ $0.11       │               │
│  └──────────────┘ └─────────────┘ └──────────────────┘ └─────────────┘               │
│                                                                                      │
│  Needs attention                                                                     │
│  ┌──────────────────────────────────────────────────────────────────────────────┐   │
│  │ ● Needs your answer  "Build a CLI…"   2 questions          [Answer →]  4m ago│   │
│  │ ● Running            demo-11  unfold · depth 2   $0.12 ▬▬▬▭▭       1m ago   │   │
│  └──────────────────────────────────────────────────────────────────────────────┘   │
│                                                                                      │
│  Recent runs                                                       [View all →]      │
│  ┌────────────────────┐ ┌────────────────────┐ ┌────────────────────┐                │
│  │ demo-11  ● Failed  │ │ goal ● Done        │ │ demo-01 ● Done     │                │
│  │ 3 packages…        │ │ "a todo CLI"       │ │ split_equally      │                │
│  │ ⌥ unfold · 4 units │ │ ⌥ delegate · 5 tasks│ │ ⌥ execute · 1 unit │               │
│  │ 24/24 tests  $0.32 │ │ audit only   $0.12 │ │ 17/17 tests  $0.06 │                │
│  │ 2d ago             │ │ 3d ago             │ │ 3d ago             │                │
│  └────────────────────┘ └────────────────────┘ └────────────────────┘                │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

The tree shape glyph (`⌥ unfold · 4 units`) uses `work_mode`, `units` and `depth` from the run row (§6).

### 4.2 Runs (`#/runs`)

```
  Runs                                                                   [New run]
  [🔍 Search goal, task, id…        ]  Status ▾  Mode ▾  Task ▾  Date ▾        41 runs
  ┌─────────────────────────────────────────────────────────────────────────────────┐
  │ Status        Run                       Mode         Tests    Cost    Time   Started │
  ├─────────────────────────────────────────────────────────────────────────────────┤
  │ ● Failed      demo-11 · 830da318        unfold d2    24/24    $0.32   6m12s  2d ago │
  │ ● Done        "a todo CLI" · 2de459f0   delegate     audit    $0.12   3m02s  3d ago │
  │ ● Done        demo-01 · 534ae1ab        execute      17/17    $0.06   1m40s  3d ago │
  └─────────────────────────────────────────────────────────────────────────────────┘
```

Filters are kept in the URL query (`#/runs?status=done&mode=unfold`). Sorting happens client-side. Empty filter results show "No runs match. Clear filters".

### 4.3 Run page header + Overview tab

```
  Runs / demo-11 · 830da318                                         [⋯] [Re-run]
  Build three independent Python packages for personal money tracking…        (24px)
  ● Failed   unfold · depth 2 · 4 units   ▬▬▬▬▬▬▭▭ $0.32 / $1.00   6m 12s   2d ago   claude-haiku
  ─────────────────────────────────────────────────────────────────────────────────
  Overview  Organisation  Timeline  Decisions 7  Regulation 2  Deliverable  Raw
  ─────────────────────────────────────────────────────────────────────────────────
  ┌ What happened ──────────────────────────────┐ ┌ Organisation ────────────────┐
  │ Root unfolded into 3 children (ledger,      │ │ ● root            unfold     │
  │ importers, reports). importers was split…   │ │ ├ ● ledger        execute    │
  │ Integration audit failed after 2 fix rounds.│ │ ├ ● importers     delegate   │
  │                                             │ │ └ ● reports       execute    │
  │ Hidden tests 24/24 ✓    Audit ✗ 2 rounds    │ │            [Open org →]      │
  └─────────────────────────────────────────────┘ └──────────────────────────────┘
  ┌ Final report ──────────────┐ ┌ Charter ─────────────────────────────────────┐
  │ summary, checks ✓/✗,       │ │ goal · deliverable · done checks (sources)   │
  │ open issues, evidence      │ │ constraints · out of scope · budget          │
  └────────────────────────────┘ └──────────────────────────────────────────────┘
  Questions & answers (when present) · Invented scope removed · Mismatch warnings
```

"What happened" is built in code from the run's events and report, with no LLM: mode decision, children, restructures, audit result, outcome.

### 4.4 Organisation

```
  [Tree | Graph]  [Search units]                               v3 · 4 units · depth 2
  ┌ Tree ───────────────────────────────┐ ┌ Inspector: importers ────────────────────┐
  │ ▾ ● root          unfold   $0.10 ▬▬ │ │ ● Done · delegate · trust: normal        │
  │   ▸ ● ledger      execute  $0.05 ▬  │ │ [Charter] [TASCOI] [Rights] [Audit] [Tasks]│
  │   ▾ ● importers   delegate $0.08 ▬▬ │ │ Goal …                                   │
  │       T1 csv  ✓   T2 ofx ✓          │ │ Done checks (with sources)               │
  │   ▸ ● reports     execute  $0.04 ▬  │ │ Budget carved $0.20 · spent $0.08 · back │
  └─────────────────────────────────────┘ │ Rights table (functions table)           │
  Interfaces (registry v2): name · owner · │ Audit rounds, checks, findings, report   │
  users · signature · history              └──────────────────────────────────────────┘
```

Graph view is the v1 xyflow canvas: units, interfaces, the task DAG for delegate units, and before/after org graphs on a restructure.

### 4.5 Timeline

```
  [List | Canvas]  [Filter text]  Unit ▾  Kind ▾ (calls, audit, decisions, alarms, health…)  ☐ meaningful only
  ── root ───────────────────────────────────────────────────────────────
  00:00.0  ● charter        Charter written (6 done checks)                    $0.01
  00:04.2  ⎇ unfold_decision Unfold into 3 children (net +0.42)
  ── root.importers ─────────────────────────────────────────────────────
  00:31.9  ▶ call_started   worker · T1 · haiku
  …        click a row → detail drawer (full data, raw call link)
```

### 4.6 Decisions

A vertical list of decision cards, newest last, each with *who decided* (function owner), *the numbers*, *the rule*, and *the outcome*.

```
  ┌ Work mode · root ──────────────────────────── decided by code ─┐
  │ unfold  (requested auto)  projected context 182k > breaking 140k│
  │ Candidates: 3-way ✓ net +0.42 (chosen) · 2-way ✓ +0.31 · …     │
  │   rules ✓ max_children ✓ coupling ✗ budget  (expand for terms)   │
  └─────────────────────────────────────────────────────────────────┘
  ┌ Restructure · split c2 ─────────── plan 3f2a… ─── ● Rolled back ┐
  │ signal budget_ahead_of_progress → diagnosis (local fix, then    │
  │ structural) → checked: authority ✓ protocol ✓ → applied v4 →    │
  │ measured 1 → 2 → rolled back to v3                              │
  └─────────────────────────────────────────────────────────────────┘
  S4 proposals / S5 rulings · interface proposals · renegotiations
```

Filter chips: All · Work mode · Unfold · S2 · S4/S5 · Restructure · Human.

### 4.7 Regulation

```
  ┌ Mgmt : work ┐ ┌ Alarms ─┐ ┌ Health signals ┐ ┌ Org versions ┐
  │ 0.38        │ │ 2 open  │ │ 5 (3 units)    │ │ v4 · 1 rollback│
  └─────────────┘ └─────────┘ └────────────────┘ └──────────────┘
  Alarms (algedonic): severity · unit · message · delivered to · state
  Health: per-unit rows × 6 signals (heat cells), click → evidence events
  Load meter: management vs work tokens per unit (bars) · decisions/min series
  Commitments: progress vs spend over time per child (small multiples)
  Spot checks · Functions table (version, rights per unit) · Org-graph versions with diffs and rollbacks
```

### 4.8 Deliverable

```
  [Files | Diff | Tests | Preview]                       [Open app ↗] [Download zip]
  files list (tree, test files tagged)  │  file viewer / diff / tests list / iframe
```

### 4.9 Raw

Calls table (seq, unit, purpose, VSM role, engine/model, turns, cost, duration, status) → row opens the raw log (`/api/runs/<id>/raw?call_id=`). Below it: the run header (engine versions, permissions), guard blocks, and the full event JSON (virtualised).

### 4.10 Tasks, New run, Architecture, Style guide

- **Tasks:** a card grid with id, size, language, an acceptance badge, the latest runs as dots, and the prompt excerpt. Clicking opens a sheet with the prompt, notes, change and limits, plus **Run this task**.
- **New run:** a dialog with:
  - Goal (textarea) or Demo task (select), as a segmented choice;
  - engine and model;
  - mode (auto, execute, delegate, unfold), with one-line explanations;
  - plant gap (demo only);
  - then Start, which lands on the live run.
- **Architecture:** the markdown doc rendered at a readable width (680px), with an S1–S5 map card on top and source links to `#/source`.
- **Style guide:** tokens (swatches in both themes), type scale, every component and its states, and empty and loading states.

---

## 5. Interaction details

- **Loading:** a skeleton of the page layout, never a spinner on a blank page.
- **Errors:** a `Callout` with the message and a Retry button.
- **Empty states:** one line and at most one action ("No runs yet" + New run).
- **Times:** relative everywhere, with the exact time in the tooltip. Durations are mono `6m 12s`. Costs are mono `$0.315`, with 3 decimals under $1.
- **Keyboard:**

  | Keys | Action |
  |---|---|
  | `⌘K` / `Ctrl+K` | palette |
  | `N` | New run |
  | `G O` / `G R` / `G T` | Overview / Runs / Tasks |
  | `1`–`7` | run tabs |
  | `[` / `]` | prev/next unit in the inspector |
  | `T` | theme |
  | `?` | shortcuts sheet |

- **Theme:** light, dark or system, stored in `localStorage["vsm-theme"]`. The default is system.
- **Accessibility:** every icon-only control has a label. Colour is never the only signal (status always has text). Contrast is AA in both themes.

---

## 6. Data and contracts

- **Kept unchanged:** every existing endpoint and type in `src/api.ts`.
- **Additive changes:**
  1. `POST /api/runs/{id}/requirements` already exists; add `api.require()` in the client.
  2. **`POST /api/runs/{id}/cancel`.** This is new, because no cancel entry point exists. The server keeps the `RunTree` of runs it started, and cancel calls `tree.cancel_all("human", reason)`, which is the existing kernel path. It returns 409 if the run isn't running in this server. It needs a backend test.
  3. **Run rows gain `work_mode`, `units` and `depth`.** They are optional, filled by `log/store.py` from `work_mode` / `unit_started` events, and rebuildable by `vsm reindex`. The UI falls back to "–".
- **Fixtures** are real recorded runs, saved via the API:
  - `830da318` (Stage 4 unfold, demo-11);
  - `2de459f0` (Stage 2 delegate, goal);
  - `534ae1ab` (Stage 1 execute, demo-01);
  - the Stage 5 fake-engine recording `stage5_restructure_run.json`, for Health and Restructuring;
  - the existing stage fixtures.

## 7. File ownership (for parallel work)

| Part | Owns |
|---|---|
| **A (first)** | `src/ui/**` (tokens, components, shell, palette), `src/App.tsx`, `src/lib/router.ts`, `src/pages/StyleguidePage.tsx`, the run page shell `src/run/RunPage.tsx` (header, tabs, live bar slot, `useRun`), and placeholder tab files |
| **B** | `src/pages/{Overview,Runs,Tasks,Architecture,Source}Page.tsx`, `src/components/NewRunDialog.tsx`, store/runs-row fields (§6.3) |
| **C** | `src/run/tabs/{Overview,Organisation,Decisions}Tab.tsx`, plus the v1 components they absorb (`UnitView`, `Unfold`, `Delegation`, parts of `Restructuring`) |
| **D** | `src/run/tabs/{Timeline,Regulation,Deliverable,Raw}Tab.tsx`, `src/run/LiveBar.tsx`, the cancel endpoint (§6.2), and the v1 `Timeline`, `Canvas`, `Regulation`, `DeliverablePane` |

**Rules for every part:**
- Existing tests stay green. If a v1 component is restyled or split, keep its export, or move its test to the new component with the same data assertions.
- Each new page gets one vitest.
- Use tokens and `src/ui` components only.
