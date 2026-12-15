# UI v3: the Sutra identity on the vsm-agents workbench

**Date:** 15 December 2026.
**Branch:** `ui-v3`, merged to `main`.
**Source of truth:** the deck "Sutra Pro, redesigned" (all 15 slides, plus the Answer, Watch and Decide mockups).
**Design doc:** [`ui/DESIGN.md`](../ui/DESIGN.md).
**Screenshots:** every page in dark and light, in [`docs/screenshots/ui-v3/`](screenshots/ui-v3/).

The principle is **"Show one thing first. The rest is one click away."** Each screen now leads with the one thing the person needs: a sentence, a state, or the one blue action.

## What changed

**Identity (design step, reviewed before the page work)**
- **Tokens:** dark-first, black, grey and white with one blue (`#346bf1`). The blue is used only for the one primary action on a screen, the selected nav item and focus rings. Green, amber and red show state, and everything else is neutral. Light is built from the same tokens, and dark is the default theme.
- **Type:** Inter for all UI text, with tight headings and a 14px body. Geist Mono only for money, times, durations, token counts, ids and code.
- **Shape:** hairline borders, 8px corners on controls and chips, 12px on cards. No filled panels and no card shadows.
- **Icons:** Lucide only, at one stroke width.
- **Motion:** the deck's six stepped motions are now the only keyframes (`src/ui/motion.css`). Fourteen other keyframes are gone: spinner, shimmer, pop, fade, sheet, toast, the legacy pulse, and the VSM pop, alarm flow, alarm pulse and glow. Reduced motion means static dots and no sweep.
- **VSM colours:** desaturated, and used only inside the VSM view and as S-tag chips. A state is always a bare dot and an S-tag is always a labelled chip, so the two can't be confused.
- **Style guide** (`#/styleguide`): shows the tokens, type, buttons, tags, state dots and every motion live.

**Pages**

| Page | Now |
|---|---|
| Shell | A left sidebar groups runs by state (Needs you, Working, Done, Failed) with counts, an outlined New run, and the page icons at its foot (name on hover, open page in blue). The top bar keeps ⌘K, the alarm count and the theme toggle. Under 1024px the sidebar folds into the menu sheet. |
| Overview | Leads with one line ("3 runs need you. 1 run is working."), then the needs-you cards (Answer is the one blue), then working runs, recent runs, and quiet totals. |
| New run | A page of its own, like a new chat (not a dialog): "What should Sutra build?", one composer with the goal, budget and Advanced as chips, a blue Start, demo tasks as suggestions. |
| Runs, Tasks, ⌘K | Status is an outlined pill with a bare dot and tags are neutral chips. Tasks' "Run this task" is the sheet's one blue. |
| Architecture | Unchanged layout. S-colours appear only in its S1–S5 map. |
| Run page | The header leads with the goal, a state pill ("Working · part 2 of 3"), spend and time. Ids, model and structure sit in the ⋯ menu. A side panel beside Overview and Timeline holds Structure (units, tasks, links to the VSM view and Organisation) and Plan & budget. |
| Question card | Questions come one at a time ("Question 2 of 4") with a blue Next question and "Decide the rest for me". It sends through the existing answer endpoint, numbering the answers when there are several. |
| Decision card | Covers an open alarm, an over-budget or failed run, and similar. It has a short title saying what is wrong, short options (the suggested one is blue), and one line on what each option costs. The options map only to existing actions: Add requirement, Cancel, Re-run or Start a new run, and Keep as it is. |
| Timeline | One quiet line per step (state mark, S-tag, plain sentence, mono time). A finished model call collapses to one line with a tick. While the run is live only the newest line sweeps, and only new rows rise in. Raw JSON stays one click away. Filters sit behind one Filter button. |
| Deliverable | Leads with the closing summary. Made files are chips, and "How it was made" (timeline, VSM, tests, diff) is one click away. |
| Organisation, Decisions, Regulation, Raw | Neutral cards and plain-word titles. Regulation leads with one sentence and puts the functions table behind a disclosure. |
| VSM tab | Same logic and zoom, with the desaturated colours, neutral selection, a static alarm and boxes that rise in. |

## What didn't fit, and why

- **The header's Answer is outlined, not blue.** On a waiting run the question card's "Next question" is already the blue action; the header button only jumps to the card.
- **"Decide the rest for me" sends a plain "use your judgement" answer for the remaining questions.** The kernel can't decide on the person's behalf, and it never sends suggested answers today, so the answer field starts empty unless the question data carries one.
- **The decision card offers only actions the server already has.** The deck's "Keep going" and "Leave it out" would need new kernel actions, and backend changes were out of scope.
- **No "Steer now / Queue for later" composer.** Mid-run steering exists only as Add requirement, which stays in the live bar.
- **Tab content is unchanged in scope.** Every v2 tab and route is kept, with VSM first. The deck has one thread per project, but our run data is a tree of units, so the timeline and side panel stand in for the thread.
- **The deck's slide-6 preview beside the conversation is not built.** The Deliverable tab keeps its own Preview view.
- **The VSM zoom keeps its camera move.** It follows the person's click; it is not a state, so it is not one of the six motions.
- **Some legacy v1 views are restyled through tokens rather than rebuilt:** the Canvas, Unfold charts and v1 UnitView.
- **Some timeline lines still read technical.** Common events and setup steps are now plain sentences, but rarer kernel events still show the kernel's own one-line summary.
- **The run list still uses a little mono:** the Shape column ("4u · d1") and the "audit" marker.

## Backend changes

None. Every route, `/api/*` call and event contract is unchanged.

## Checks

- `tsc --noEmit` is clean. vitest: 29 files, 180 tests passed (163 before v3). New tests:
  - `RunSidebar.test.tsx`: grouping, counts, the open run, page icons and `aria-current`;
  - `run_cards.test.tsx`: the question card, the decision card, the situations and the side-panel data;
  - the Overview lead line and its one blue, and the timeline collapse, tick, sweep and rise.
- **Python suite:** 417 passed in the default run, plus 61 passed with `-m slow`, so 478 in total.
- **Assertions changed** (no data assertion removed):
  - the S-tag colour now sits on the neutral chip;
  - the live-bar answer now goes through the question card, which joins the answers;
  - the Overview mini tree moved to the side panel;
  - the Regulation functions table sits behind a disclosure;
  - the timeline row label is read from `data-action`;
  - the decision-card S-tag moved from the title to the meta line.
- **Contrast:** every text token is at least 4.5:1 on `--bg`, `--surface` and `--chip` in both themes. The light S-colours were darkened to pass.
- **Screenshots:** `ui/web/scripts/ui_v3_screenshots.mjs` serves the build with a mock API over the recorded fixtures, using its own headless Chromium, and never touches :8787. It produced 17 pages × 2 themes with no page or console errors.

## How it was built

The design step (tokens, motion, style guide, DESIGN.md) was reviewed first. Then three Claude Opus 5.5 children worked in parallel worktrees, each owning its own files:
- A: shell, sidebar and the top-level pages;
- B: the run header, side panel and both cards;
- C: the run tabs, timeline and VSM theme.

Their branches merged without conflicts. A few cross-part fixes followed:
- no duplicate Re-run on a failed run;
- a neutral selected tree row;
- unfilled notes;
- a smaller run title;
- plain setup lines in the timeline.
