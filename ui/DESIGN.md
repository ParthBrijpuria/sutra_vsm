# Workbench v3: the Sutra identity

UI v3 re-themes the v2 workbench (Stages 0–5 plus one mode) with Sutra's identity, taken from the design deck **"Sutra Pro, redesigned"** (11 Dec 2026). We take the deck's design language, not its screens: this app is a VSM workbench, not Sutra Pro's chat app. Every feature, route, endpoint and event contract of v2 stays. v3 is a restyle plus a few layout moves, not a rewrite.

The v2 document this replaces is in git history (`ui/DESIGN.md` before the ui-v3 branch).

**The one idea**

> **Show one thing first. The rest is one click away.**

Each screen leads with the one thing the person needs now. For a run, that is its state and the one action, if there is one. Labels, logs, raw events and numbers wait behind a click, a disclosure or a side panel. This is the test for every screen.

**Principles**

1. **One thing first.** One sentence or one state, then the evidence one click below.
2. **Colour means something.** Black, grey and white. One blue, only for the one primary action on a screen and the selected nav item. Green is working, amber needs you, red failed. Nothing else is coloured.
3. **One motion per state.** Six motions in the whole app (§1.5); nothing else moves.
4. **Plain words.** Short full sentences that say what happened and what the person needs to do (§1.7).
5. **Same data contracts.** The UI reads the same `/api/*` endpoints and event schema as v2 (§6).

---

## 1. Tokens

All tokens are CSS custom properties in `src/ui/tokens.css`, keyed on `:root[data-theme="dark"|"light"]`. Components use tokens only, never raw hex values. **Dark is the primary theme** and the default when nothing is saved (`src/ui/theme.ts`, `index.html`). Light is derived from the same tokens: white surfaces, the same blue, the same state hues darkened for contrast. The theme toggle (light / system / dark) keeps working.

### 1.1 Colour

| Token | Dark | Light | Use |
|---|---|---|---|
| `--bg` | `#000000` | `#ffffff` | page |
| `--bg-subtle` | `#0a0a0a` | `#fafafa` | sunken areas, code |
| `--surface` | `#131313` | `#ffffff` | raised: popovers, dialogs, the composer, side panels |
| `--surface-hover` | `#1a1a1a` | `#f5f5f5` | row / item hover |
| `--chip` | `#262626` | `#f0f0f0` | chips and tags |
| `--border` | `#2e2e2e` | `#e5e5e5` | hairlines, 1px |
| `--border-strong` | `#3a3a3a` | `#d4d4d4` | inputs, outlined buttons, status pills |
| `--fg` | `#f5f5f5` | `#0a0a0a` | headings, primary text |
| `--fg-body` | `#d4d4d4` | `#262626` | body text |
| `--fg-muted` | `#a3a3a3` | `#5c5c5c` | secondary text |
| `--fg-faint` | `#8f8f8f` | `#737373` | hints, placeholders, axis labels |
| `--accent` | `#346bf1` | `#346bf1` | **the one primary action**, the selected nav item, focus rings |
| `--accent-fg` | `#7da2ff` | `#2856d1` | links and the soft accent |
| `--ok` | `#3ecf8e` | `#15803d` | state: working (filled, pings), done (hollow ring) |
| `--warn` | `#f5b82e` | `#b45309` | state: needs you (pulses), over budget |
| `--err` | `#ff6166` | `#dc2626` | state: failed, alarm |
| `--add` / `--del` | = ok / err | = ok / err | diff lines (with `*-bg` tints) |

**Blue rule.** `--accent` is never decoration: no blue borders, bars, icons or headings. A screen has at most one blue button. The top bar's **New run** is blue only where the page has no primary action of its own; on a run page that needs an answer, the answer is the blue button and New run turns outlined.

**State rule.** Every run status maps to one of four tones in `statusTone()`; the tone shows as a bare 8px dot, never as a filled panel:

| Tone | Statuses | Dot |
|---|---|---|
| live | `running`, null | green, pings |
| ok | `done`, `ok`, `passed` | green hollow ring |
| warn | `needs_human` (pulses), `over_budget`, `budget_short`, `out_of_turns`, `bad_answer`, `usage_limited` | amber |
| err | `failed`, `timed_out`, `auth_error`, `infra_error`, `cancelled` | red |

**Contrast.** Every text colour holds at least 4.5:1 on `--bg`, `--surface` and `--chip` in both themes (checked when the tokens were set; e.g. `--fg-faint` 5.4:1 on `#1a1a1a`, white on `--accent` 4.65:1). Focus rings are blue and always visible.

### 1.2 VSM colours vs the one-blue rule

Beer's legend stays: **S1 green, S2 yellow, S3 blue, S3\* teal, S4 orange, S5 pink, alarm red** (`--sys-*`). In v3 they are desaturated to sit on black (light versions darkened to 4.5:1 on `--chip`), and they appear in exactly two places:

1. **inside the VSM diagram and its zoom view** (`src/run/vsm/**`);
2. **as small S-tags**: labelled text chips (`<STag>`: "S3" in the system colour on `--chip`). Each has a one-line tooltip saying what the system does.

An S-tag is always text in a chip; a state is always a bare dot. They can't be confused. Everywhere outside the VSM view the deck's rule wins: neutral, one blue, and green/amber/red for state. Coloured bars, tinted rows and S-coloured borders outside the VSM view are removed.

### 1.3 Type

- **Inter** (400–700, `@fontsource-variable/inter`, OFL) for all UI text.
- **Geist Mono** (self-hosted from `geist`, OFL) **only** for money, times, durations, token counts, ids and code. Not for labels, tags, counts of things or S-tags.
- Headings are tight, as in the deck: `-0.02em` at 16–24px, `-0.03em` at 32px. Body is a calm 14px.

| Size | Weight | Use |
|---|---|---|
| 32 | 500 mono | KPI number |
| 24 | 600 | page title, run goal |
| 20 | 600 | card title |
| 16 | 600 | section title |
| 14 | 400 | body (default) |
| 13 | 400 | table rows, controls |
| 12 | 500 | caption, tag, meta |

### 1.4 Shape, space, elevation

- **Icons:** Lucide only (`lucide-react`), via `<Icon>`: 16px, one stroke width (1.5, absolute) everywhere.
- **Borders:** hairline 1px. No heavy filled panels: cards are transparent with a border.
- **Corners:** 8px (`--r-sm`) for controls and chips, 12px (`--r-md`) for cards and panels, full for dots and status pills.
- **Shadows:** none on cards. Popovers, menus, the ⌘K palette and toasts get the faintest (`--shadow-pop`).
- **Space:** a 4px grid (`--s-1`…`--s-12`), gutter 24px (16px under 720px).

### 1.5 Motion

Each state gets one motion, and nothing else moves. These are the only six `@keyframes` in the app (`src/ui/motion.css`). The timings are stepped, so they tick like a terminal cursor.

| State | Motion | Timing | Class |
|---|---|---|---|
| Working (run / unit) | the status dot pings | 2 s loop, 8 steps | `.mo-ping` (on `<Dot tone="live">`) |
| Needs you | the dot turns amber and pulses | 2 s loop, 6 steps | `.mo-pulse` (on `<Dot attention>`) |
| Running step (newest timeline line) | light sweeps across the text | 2.2 s loop, 30 steps | `.mo-sweep` |
| New row | rises 4px and fades in | 0.18 s | `.mo-rise` |
| Step done | the tick draws itself | 0.2 s | `.mo-tick` |
| Page loading | a bar creeps to 90% | 5.3 s | `.mo-load` |

Removed in v3: the spinner (busy buttons show the working dot), skeleton shimmer (skeletons are static; the page bar shows loading), popover/dialog/sheet fade-and-scale, the VSM box pop (now `.mo-rise`), the VSM alarm flow and pulse (an open alarm is shown by colour and weight), and the VSM highlight glow (now a static neutral halo). Hover and colour changes keep a 150ms transition; the VSM zoom keeps its rAF camera move, because it follows the person's click and is not a state.

`prefers-reduced-motion: reduce`: dots are static, there is no sweep, one-shot motions are skipped.

### 1.6 Focus and keyboard

`:focus-visible` gets a blue 2px ring with a 2px `--bg` gap, the same on every interactive element. Everything is reachable by keyboard; shortcuts are unchanged from v2 (§5).

### 1.7 Voice

- Plain, short, full sentences. Say what happened and what the person needs to do: "The run stopped. It needs your answer to go on."
- No jargon in headings. VSM terms (S1–S5, S3\*, algedonic) appear as tags and in the VSM view, each with a one-line tooltip.
- A decision card's title says what is wrong in about six words: "One check failed twice."
- Empty states are one sentence plus one action: "No runs yet." + **New run**.
- Numbers keep their units and mono: `$0.315`, `6m 12s`, `12.4k tokens`.

---

## 2. Components and shell

The v2 components in `src/ui/` stay, restyled by the tokens. Changes in v3:

| Component | v3 |
|---|---|
| `Button` | `primary` is the blue action (`--accent`, white text); one per screen. `secondary` is outlined and transparent, `ghost` is text. `loading` shows the working dot instead of a spinner. |
| `Badge` | a tag: `--chip` background, 8px corners; a tone colours only the text. |
| `StatusBadge` | an outlined pill with neutral text; the state is its bare dot. |
| `Dot` | bare 8px state dot: live pings, `attention` pulses amber, ok is a hollow ring. |
| `STag` | a labelled text chip in its system colour on `--chip`, Inter not mono, with a one-line tooltip. |
| `Card` | transparent, hairline border, 12px corners. |
| `Skeleton` | static. |
| new `QuestionCard` | one question at a time: "Question 2 of 4", the question, a suggested answer in the field, **Next question** (blue) and **Decide the rest for me**. |
| new `DecisionCard` | one card per decision or alarm that needs the person: a short title (about six words), one line on what happened, short option buttons (the suggested one is blue), one line on what each option costs. |
| new `RunSidebar` | runs grouped by state (Needs you · Working · Done/Failed) with counts, above the page links; page links are icons at the foot (name on hover, open page highlighted). |

**Shell.** v2 had a top bar and no sidebar. v3 moves to the deck's layout on wide screens: a left sidebar (`--sidebar-w` 248px) with **New run**, the runs grouped by state, and the page icons (Overview, Runs, Tasks, Architecture) at its foot. The top bar keeps search (⌘K), the alarm count and the theme toggle. Under 1024px the sidebar collapses into the existing menu sheet.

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


## 4. Before → after, per page

| Page | v2 (before) | v3 (after) |
|---|---|---|
| **Shell** | top bar with four text links; no sidebar | sidebar: runs by state above page icons; top bar keeps ⌘K, alarms, theme |
| **Overview** | KPI row first, then needs-attention, then recent cards | one line first ("2 runs need you" / "Nothing needs you"), the needs-you cards, then working; KPIs move below |
| **Runs** | table with coloured status badges | same table and filters; outlined status pills with a bare dot; mono only on cost, time and ids |
| **Tasks** | card grid with tinted badges | same grid; neutral tags; **Run this task** is the sheet's one blue button |
| **Architecture** | doc with an S1–S5 map card | unchanged layout; S-colours stay only in the map (a VSM view) |
| **New run** | dialog over the current page, black primary | a page of its own, like a new chat: "What should Sutra build?", one composer with the goal, budget and Advanced (engine, model, demo task) as chips, demo tasks as suggestions; **Start** is the blue action |
| **Run page** | header + tabs; tabs compete for attention | header leads with the state pill and the one action. Timeline reads one quiet line per step with who did it (unit + S-tag); only the newest line sweeps; finished steps collapse to one line with a tick. Structure (organisation / VSM) and plan / budget sit in a side panel beside the timeline. Questions come one at a time (`QuestionCard`); decisions and alarms that need the person are one `DecisionCard`. The deliverable shows the closing summary, made files as chips, and how it was made one click away. Every v2 tab and route stays. |
| **Live bar** | Answer / Add requirement / Cancel strip | Answer becomes the `QuestionCard`; Add requirement and Cancel stay, outlined |
| **⌘K** | palette | same groups and keys; restyled |
| **VSM tab** | Beer diagram, saturated colours, alarm flow animation | same logic and zoom; desaturated colours, static alarm, boxes rise in |
| **Style guide** | tokens and components | tokens, type, buttons, tags, state dots and every motion live |

## 5. Interaction details

- **Loading:** the page bar creeps to 90% while the page loads; skeletons of the page layout are static.
- **Errors:** a `Callout` with the message and a Retry button.
- **Empty states:** one sentence and one action.
- **Times:** relative everywhere, exact time in the tooltip. Durations mono `6m 12s`; costs mono `$0.315`.
- **Keyboard:** unchanged from v2: ⌘K / Ctrl+K palette, `N` new run, `G O` / `G R` / `G T`, `1`–`8` run tabs, `[` / `]` units, `T` theme, `?` shortcuts.
- **Theme:** dark (default), light or system, stored in `localStorage["vsm-theme"]`.
- **Accessibility:** every icon-only control has a label; colour is never the only signal (state always has text); text contrast at least 4.5:1 in both themes.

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

