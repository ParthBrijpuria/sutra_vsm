# Workbench UI (Stage 0): report

`vsm ui` starts a local web app on **http://localhost:8787** (bound to 127.0.0.1 only). The command builds the frontend once, and again whenever its sources change, then serves it from FastAPI.

## What was built

| Piece | Where | Notes |
|---|---|---|
| Backend | `ui/server/app.py` | FastAPI with these endpoints: `GET /api/runs` (filters: `task`, `status` including `running`, `q`), `GET /api/runs/{id}` (header + common events), `GET /api/runs/{id}/stream` (**SSE**), `/diff`, `/tests`, `/raw`, `POST /api/runs`, `GET /api/tasks`, `GET /api/meta`, plus the SPA fallback |
| Build helper | `ui/server/build.py` | Runs `npm install` (first time only) and `npm run build` when `dist/` is missing or older than the sources |
| CLI | `cli.py` → `vsm ui [--port] [--no-open] [--rebuild]` | Uses uvicorn on 127.0.0.1 |
| Frontend | `ui/web/` (React 18 + TypeScript + Vite 5) | Runtime dependencies are only `react`, `react-dom` and `@xyflow/react` (React Flow, installed and not used yet). A hand-rolled hash router, diff parser and CSS: no UI kit, no router library, no state library |
| Runs list | `pages/RunsPage.tsx` | Task, role, engine, model, status, duration, cost, output tokens and tests per run. Filter by task or status, and search. Refreshes every 3 s |
| Run page | `pages/RunPage.tsx` | Header with versions from the run header (CLI version, model, permissions, executor, project/task/roles commits, host). Stats show cost, tokens, turns, agent time, diff size and acceptance. Four tabs: **Timeline**, **Diff** (unified or side by side), **Tests** (from the clean check copy) and **Raw** (engine JSONL, click a line to pretty-print) |
| Timeline | `components/Timeline.tsx`, `lib/timeline.ts` | One row per meaningful step with elapsed time; click a row to expand its full content. Tool results fold into their tool call. A "show all events" toggle reveals thinking, notices and results. Unknown types render as a **generic row** (type, time, JSON preview, "new type" flag). Events are **grouped by `unit_id`**, with parent links and nesting depth |
| Live view | SSE plus `EventSource` | Tails the common-event file (`log.events.Tail`), so it works for runs started from the terminal. Reconnects use `?after=<seq>` |
| New run | `components/NewRunDialog.tsx` → `POST /api/runs` | Calls `kernel.runner.run_with_retries`, the same function `vsm run` uses, on a background thread. Both engines are selectable since Stage 0b (Codex is marked "no budget/turn limits: timeout only"); an unknown engine gets 400. Only one run at a time: a second request gets 409 |
| Task gallery | `pages/TasksPage.tsx` | Prompt, size, language, role, notes, follow-up, the latest 5 runs, and a Run button |
| Navigation | `App.tsx` `NAV` | Runs and Tasks, plus disabled **Organization (Stage 3)**, **Health (Stage 5)** and **Learning (Stage 6)**, each with a one-line note |
| Look | `styles.css` | Dark and light themes (follows the system setting, with a toggle saved in localStorage). One colour per status: ok, bad_answer, over_budget, out_of_turns, timed_out, usage_limited, auth_error, infra_error, plus running. Monospace is used only for code, diffs, raw lines and IDs |
| Roadmap and rule | `ui/ROADMAP.md`, `README.md` | Which views each stage adds, and the rule "a stage is not done until its features are visible in the UI" |

## Reuse instead of duplication
- **`log/events.py`:** the tailing logic is now a shared `Tail` class. Both `vsm show --follow` and the SSE endpoint use it, and the old inline loop was replaced.
- **`log/store.py`:** a new `list_runs()` query (filters and search) is used by the UI.
- **`viewer/show.py`:** the "which events are meaningful" rule is now `is_meaningful()`, used by the terminal viewer and sent to the browser as `event.meaningful`. The browser doesn't reimplement it. One behaviour change: unknown agent event types are now shown by default, in the terminal too.
- **`kernel/runner.py`:** `run_task` and `run_with_retries` accept an optional pre-assigned `run_id`, so the UI can link to the run before its first event is written.
- **Index freshness:** the backend calls `store.index_run()` for any events file that is new or changed since the last request. This is how runs started from the terminal appear before the kernel's own end-of-run indexing.

## Verified
- **`vsm ui`:** it opens the app and lists all 6 existing runs, each viewable with all four tabs.
- **Terminal run, followed live:** I started `vsm run --task demo-01` from the terminal and opened its page while it was running. The timeline grew from 5 to 16 rows over SSE, then the status turned `ok` and the live dot went off.
- **"New run" button:** started demo-02, which finished `ok` with 8/8 acceptance tests. Its Diff, Tests and Raw tabs were filled in.
- **Doors tests:** the two-doors tests pass. A new test also checks that `ui/server/` never spawns a process, except `build.py` running npm.
- **Fake event and fake units:** I injected an unknown `s3_star_audit` event and `unit_id`s into a copy of a real log, and it rendered correctly: a run-level group, unit `u-worker-1 ↳ parent u-root`, and unit `u-audit` holding the generic "new type" row. Afterwards I deleted the copy and reindexed.
- **Backend tests** (`tests/test_ui_api.py`, 8 tests): the API covers list, detail, filters, diff, tests, raw, bad IDs, tasks, meta, new run through the kernel (409 for a second run, 400 for codex, 404 for an unknown task) and the SPA fallback. The **SSE stream** tests cover replay of a closed run, `after=` resume, and a live run where another writer appends events. Another test passes unknown event types and unit IDs through.
- **Frontend tests** (`npm test`, vitest, 5 tests): a smoke test renders the whole app with `renderToString`. The others check tool-result folding, generic unknown types, unit grouping and depth, and the diff parser with side-by-side pairing.
- **Full suite:** `pytest` gives 54 passed, and `npm run build` makes 168 kB of JS (54 kB gzipped).

## Differences from the brief
- **`vsm list` and the UI list show "running"** for runs with no `run_finished` yet. A run whose process was killed hard will stay "running" forever. There is no liveness check, because there's no process registry in Stage 0.
- **The runs list polls every 3 s** instead of using SSE. Only run pages stream, which is what the brief asked for. Polling the list is simpler and cheap at this scale.
- **The frontend smoke test uses `renderToString`** instead of a DOM library such as jsdom or Testing Library, to keep dependencies low.
- **No URL query state for list filters.** Run tabs are in the URL (`#/runs/<id>/timeline`), but filters reset on reload.
- **Pinned versions:** React 18.3, Vite 5.4, TypeScript 5.6, vitest 2.1 and @xyflow/react 12.3. These are older, well-known versions, not the latest. npm 11 skipped esbuild's install script, and the build works without it.
- **Grouping order:** in unit-grouped mode, run-level events are listed first as their own group, rather than interleaved by time with unit events.

## Known gaps
- **No authentication.** Safety relies on binding to 127.0.0.1. Anyone with local access to the machine can start runs.
- **The one-run-at-a-time guard covers UI-started runs only.** A run started from the terminal at the same time is not blocked.
- **No pagination.** The list is capped at 500 rows, and large raw logs are sent whole.

## Stage 0b additions
- Codex runs show in every view without Codex-specific UI code: the timeline renders the
  adapter's common events (`Shell $ …` tool calls, `Patch add …` for file changes, a
  `final` row per completed turn), cost shows "–" (the subscription reports tokens, not
  money), and the Raw tab shows `<run_id>.codex.jsonl` verbatim.
- The header's *permissions* line now renders each adapter's own summary: Claude's
  permission mode and tools, or Codex's sandbox, network and approval policy.
- Verified in the browser: three demo-01 Codex runs replayed, and a demo-02 Codex run
  started from **New run** that streamed live and finished ok 8/8.


## Architecture page, models and Codex sign-in (this change)
No run behaviour changed: the kernel, adapters, sandbox and event schema work exactly as before.
The only runtime differences are the role default for tasks that name no role (none do today)
and the removed Codex write-back (described below).

**Docs**
- New [`docs/architecture.md`](architecture.md), in simple English:
  - a flowchart of one run;
  - a component diagram showing which file owns what and the two-doors boundary;
  - a sequence diagram of one Claude run, with events in their real order;
  - a folder table (what each folder does now, and which stage fills it later);
  - "What happens on disk" under `%TEMP%\vsm-runs` and `var\`.
  Every diagram box carries `click … href "../<file>"` (or a sequence `link`) pointing at its source file.
- The Codex sign-in docs were updated for the removed write-back: `codex_auth.md`, `stage0_report.md`, and `stage0_plan.md` row 12. New `stage0_plan.md` row 20 records the model policy.

**UI**
- New **Architecture** item in the left nav (`#/architecture`). It renders `docs/architecture.md`:
  - The text is rendered with `marked`, and inline code that names a repo path becomes a link.
  - Each ```` ```mermaid ```` block is drawn with Mermaid. Mermaid is loaded with a dynamic `import()`, so only this page downloads it.
  - Mermaid is initialised with `securityLevel: "loose"`, because the stricter levels drop `click`/`link` hrefs. That is acceptable here because the diagrams come only from our own doc file. `htmlLabels: false` makes labels SVG text: with HTML labels, our page CSS changed text size after Mermaid had measured it, so labels were clipped.
  - Diagrams follow the light/dark theme.
- New **source viewer** (`#/source/<path>`): breadcrumbs, folder listings, and files with line numbers. Clicking any diagram box lands here.
- New endpoints, read-only:
  - `GET /api/architecture` returns `{path, markdown}`.
  - `GET /api/source?path=` returns a folder listing or a file's text.
  - Safety rules for `/api/source`:
    - paths resolving outside the project → 400;
    - hidden entries → 403: `var/`, `.venv`, `.git`, `node_modules`, `dist`, caches, `*.egg-info`, `.env*`, anything named like a credential, `auth.json`, `.claude`, `.codex`;
    - missing → 404;
    - binary files, and files over 400 KB, return a note instead of their contents.
- **New run** dialog: new *Role* select ("task default", `worker`, `quick`). The choice is passed to the kernel's existing `role` argument.
- Fixed a CSS clash: Mermaid's `.label` class picked up our uppercase `.label` style. That style is now reset inside `.diagram`.
- New pinned dependencies: `mermaid@11.17.2` and `marked@15.0.12`.

**Models (`engines.yaml`)**
- Claude is the default engine. Roles use only Claude **haiku** or **sonnet**:
  - `worker` = sonnet;
  - new `quick` = haiku, with the worker's tools and a role prompt in `roles/quick.md`, for small or simple jobs.
- `default_role: quick` applies when a task names no role. `kernel/config.default_role()` reads it, and `Task.role` is now optional. All current tasks still say `role: worker`.
- Codex stays configured (`engines.codex`) and selectable with `--engine codex` or in New run, but no role uses it by default.

**Codex sign-in safety**
- The host `~/.codex/auth.json` is now only ever **read**. If a run refreshes its per-run copy, `check_refresh()` logs a single WARNING notice per run (`data.auth_refresh`). The notice says the host file was left untouched, and that `codex login` fixes it if Codex later reports being logged out.
- The old `sync_back` write-back is gone.

**Tests added or changed**
- `tests/test_config.py` (4 tests): enforces the model policy. Every task's role must exist.
- `tests/test_codex_adapter.py`: the write-back tests were replaced with two tests:
  - a refreshed copy only warns, and the host file's bytes and mtime stay unchanged, with no temp files left beside it;
  - the warning is emitted as an event.
- `tests/test_ui_api.py`:
  - the architecture doc has at least 3 Mermaid blocks;
  - every diagram link target opens (200);
  - file and folder listings work;
  - parametrised refusals for path escapes (400), hidden paths (403) and missing files (404).
- `ui/web/src/lib/architecture.test.ts`: tests for doc splitting and link rewriting. The smoke test now expects the Architecture nav item.
- Verified in the browser:
  - all 3 diagrams render with no errors;
  - 41 box links, and no label is wider than its box;
  - the sequence diagram has 21 messages in order;
  - clicking `cli.py` opens `#/source/cli.py` with line numbers.

## UI restyle

The workbench defaults to dark and remembers the selected theme. Thin borders, compact controls and monospaced measurements separate run history, the active view and its context. On narrow screens the context moves below the main view.

New run uses a task picker and the saved prompt. Options contains role and model overrides. The sidebar groups indexed runs by status. The timeline pairs tool calls with results, and the right panel shows measured usage, acceptance results, permissions and versions. The Deliverable pane now replaces the Diff, Tests and Raw tabs.

[The UI roadmap](../ui/ROADMAP.md) places charters and S3* audits in Stage 1, the dependency graph and worker lanes in Stage 2, Organization in Stage 3, and full S2–S5 coordination and S5 rulings in Stage 4. Health and Learning follow in Stages 5 and 6. Stage 0 has no per-function call counts. Voice input has no assigned UI stage.

## Stage 1 UI

New run starts one unit. At the user’s request, plain mode and role selection were removed from the launcher. Existing Stage 0 runs still open in Timeline.

Enter a free-text goal and click Start run or press Ctrl/Cmd+Enter. The first line (up to 80 characters) labels the run. Custom goals rely on the unit audit without hidden acceptance tests. Choosing a demo sends its task ID instead and enables the optional planted gap under Options. Both paths support Claude Code, optional Codex and a model override.

Unit runs open on the Unit tab. The budget ledger marks cumulative estimated spend after each call. The charter connects done checks to source text in the goal and human clarifications. Expand a call for its timeline and raw log. Audit rounds show code checks, reviewer evidence, skipped reviews and verdicts. The upward report separates worker claims from measured results. Guard blocks and mismatches appear above the budget.

Canvas uses React Flow 12.3.6 and Dagre 1.1.5. Both canvas views derive the same graph from common events. Organization starts collapsed. Work shows calls and audits, with review calls inside audits and S4 retries as return edges. S2 stays idle. The unit container supports child units through parent_unit_id.

### Browser verification

Checked the production build at http://127.0.0.1:8787 using existing runs. No live run or answer was submitted.

- Run 7bd30054 had six calls, 13 highlighted sources, two failed audits and one pass, two retries and 22/22 acceptance tests. See [Unit and budget](screenshots/stage1/unit.png), [sources](screenshots/stage1/sources.png), [call timeline](screenshots/stage1/call.png), [audit](screenshots/stage1/audit.png) and [report](screenshots/stage1/report.png).
- Checked [Work](screenshots/stage1/work.png), [Organization](screenshots/stage1/org.png), [light theme](screenshots/stage1/light.png) and [audit inspector](screenshots/stage1/inspector.png).
- Checked [waiting run 7157c952](screenshots/stage1/needs.png) and [legacy run a0c84319](screenshots/stage1/plain.png).
- The updated [New run](screenshots/stage1/new.png) and [Runs list](screenshots/stage1/runs.png) use the production build with mocked API responses. Chromium checks covered the goal header and legacy Timeline replay. No live run was started.

### Verification and backend limitation

The single-mode update passed the production build, 21 Vitest tests and 20 API tests. The earlier Stage 1 verification passed 15 Vitest tests, including a mocked answer and resume using the saved demo-08 events. Pytest passed 133 tests with 15 deselected. Vite warned about large chunks and Starlette warned about its deprecated httpx test client integration.

The server sets closed when any run_closed exists. The stream also ends at the first run_closed even when its sequence precedes the requested cursor. The UI reconnects after the last sequence on answer, checks the latest event, and polls the run every second if the stream ends before the resumed run closes. A live answer remains untested to preserve quota.

### Deliverable pane

Unit, Timeline and Canvas share a right column above the run summary. Older tab links fall back to Unit for unit runs and Timeline for plain runs. The pane refreshes `GET /api/runs/{id}/deliverable` on status changes and stream closure. Web output opens directly on the UI server, with a copyable URL and a sandboxed preview. Both output types offer individual files and a ZIP archive.

[Web preview](screenshots/stage1/deliverable-web.png) ? [Files](screenshots/stage1/deliverable-files.png)
