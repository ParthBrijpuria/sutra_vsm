# Architecture (Stage 1)

This page describes the system as it is **today**: a task is done by **one unit**, which makes
several agent calls in one run (charter, work, review, rework). Sections 1–3 show the Stage 0
run loop every call still goes through; section 6 shows the unit around it. Everything later
stages add (more units, VSM systems, learning) plugs into the same loop and the same event log.

The workbench UI renders this file on its **Architecture** page. Click a box there to open
its source file. In the diagrams, every `click … href "../<path>"` line points at the file
that owns the box.

## 1. One run, end to end

A run starts from the CLI (`vsm run`) or from the UI's **New run** button. Both call the
same kernel function. The agent works in a throwaway folder. Its output is frozen, and
then it's tested in a *second* copy that the agent never touched.

```mermaid
flowchart TD
  cli["CLI: vsm run &quot;goal&quot;<br/>cli.py"] --> runner
  ui["UI: New run (free-text prompt)<br/>ui/server/app.py"] --> runner
  runner["kernel/unit_runner.py<br/>run_unit()"] --> create
  subgraph sandbox_box["sandbox/manager.py: LocalSandbox"]
    create["create()<br/>temp run folder"] --> setup["setup()<br/>copy starter, git init,<br/>commit 'start'"]
  end
  setup --> adapter["Engine adapter<br/>adapters/claude_cli.py"]
  adapter --> executor["LocalExecutor<br/>sandbox/manager.py<br/>Job Object, minimal env"]
  executor --> claude["claude.exe<br/>works in run folder"]
  claude --> stream["event stream<br/>stream-json on stdout"]
  stream --> raw["raw JSONL<br/>var/logs/&lt;id&gt;.claude.jsonl"]
  stream --> common["common events<br/>log/events.py"]
  common --> evlog["var/logs/&lt;id&gt;.events.jsonl"]
  evlog --> sqlite["SQLite index<br/>log/store.py"]
  sqlite --> viewer["viewer: vsm show<br/>viewer/show.py"]
  sqlite --> webui["web UI<br/>ui/web"]
  evlog -. live tail .-> viewer
  evlog -. live SSE .-> webui
  claude --> freeze["freeze()<br/>copy work to var/runs/&lt;id&gt;/final<br/>+ diff.patch"]
  freeze --> check["check copy<br/>a second, separate folder"]
  check --> acc["acceptance tests<br/>tasks/&lt;id&gt;/acceptance_tests"]
  acc --> tests["var/runs/&lt;id&gt;/tests.json"]
  tests --> sqlite

  click cli href "../cli.py" "cli.py"
  click ui href "../ui/server/app.py" "ui/server/app.py"
  click runner href "../kernel/unit_runner.py" "kernel/unit_runner.py"
  click create href "../sandbox/manager.py" "sandbox/manager.py"
  click setup href "../sandbox/manager.py" "sandbox/manager.py"
  click adapter href "../adapters/claude_cli.py" "adapters/claude_cli.py"
  click executor href "../sandbox/manager.py" "sandbox/manager.py"
  click claude href "../adapters/claude_cli.py" "adapters/claude_cli.py (resolve_binary)"
  click stream href "../docs/sample_claude_stream.jsonl" "a real stream"
  click raw href "../adapters/claude_cli.py" "adapters/claude_cli.py (run)"
  click common href "../log/events.py" "log/events.py"
  click evlog href "../log/events.py" "log/events.py"
  click sqlite href "../log/store.py" "log/store.py"
  click viewer href "../viewer/show.py" "viewer/show.py"
  click webui href "../ui/web/src/App.tsx" "ui/web/src/App.tsx"
  click freeze href "../sandbox/manager.py" "sandbox/manager.py (freeze)"
  click check href "../sandbox/manager.py" "sandbox/manager.py (check)"
  click acc href "../tasks" "tasks/"
  click tests href "../sandbox/manager.py" "sandbox/manager.py (_parse_junit)"
```

In plain words:
1. The **unit runner** writes a header (versions, permissions) and asks the **sandbox** for a fresh folder: empty for a free-text goal, or holding a demo task's starter code. (The charter, audit and rework calls around the work call are in §6.)
2. The **adapter** turns a `RunSpec` into a `claude` command and hands it to the **executor**, which starts it inside a Windows Job Object.
3. Every line `claude.exe` prints is saved **unchanged** (raw JSONL). It is also translated into our **common events**, which are appended to the event log and indexed in SQLite.
4. When the agent stops, the sandbox **freezes** the folder (files + diff). It then copies the frozen files into a **separate check folder**, adds the acceptance tests there, and runs them. The result goes to `tests.json`.
5. The temp folders are deleted. Only `var/` remains.

## 2. Components: who owns what

The **two-doors rule**: only `adapters/claude_cli.py` builds `claude` commands, only
`adapters/codex_cli.py` builds `codex` commands, and only `sandbox/manager.py` starts
processes (and, later, calls Docker). The kernel, the log, the viewer and the UI never start
an agent. `tests/test_two_doors.py` enforces this by scanning the source.

```mermaid
flowchart LR
  subgraph entry["Entry points"]
    cli["cli.py<br/>vsm run / show / list / reindex / check-task / ui"]
    server["ui/server/app.py<br/>FastAPI on 127.0.0.1, SSE"]
  end
  subgraph kernel["kernel/"]
    runner["unit_runner.py<br/>run_unit, answer_unit, retries"]
    helpers["runner.py<br/>make_engine, config guard,<br/>run ids"]
    config["config.py<br/>engines.yaml + roles/"]
    tasks["tasks.py<br/>task folders"]
    versions["versions.py<br/>commits, host info"]
    taskcheck["taskcheck.py<br/>tests fail on starter,<br/>pass on reference"]
  end
  subgraph doors["THE DOORS: the only code that builds agent commands or starts processes"]
    claude_ad["adapters/claude_cli.py<br/>builds claude commands"]
    codex_ad["adapters/codex_cli.py<br/>builds codex commands"]
    manager["sandbox/manager.py<br/>LocalSandbox + LocalExecutor<br/>starts every process"]
  end
  base["adapters/base.py<br/>RunSpec, RunResult, Status,<br/>Engine / Executor / Proc"]
  winjob["sandbox/winjob.py<br/>Windows Job Object"]
  subgraph logbox["log/"]
    events["events.py<br/>common events, JSONL"]
    store["store.py<br/>SQLite index"]
  end
  viewer["viewer/show.py<br/>text rendering"]
  web["ui/web/<br/>React app"]

  cli --> runner
  server --> runner
  runner --> helpers
  runner --> config
  runner --> tasks
  runner --> versions
  runner --> claude_ad
  runner --> codex_ad
  runner --> manager
  runner --> events
  runner --> store
  taskcheck --> manager
  claude_ad --> base
  codex_ad --> base
  manager --> winjob
  claude_ad -. "Executor.start()" .-> manager
  codex_ad -. "Executor.start()" .-> manager
  cli --> viewer
  server --> store
  server --> viewer
  web -- "HTTP + SSE" --> server
  viewer --> events

  click cli href "../cli.py" "cli.py"
  click server href "../ui/server/app.py" "ui/server/app.py"
  click runner href "../kernel/unit_runner.py" "kernel/unit_runner.py"
  click helpers href "../kernel/runner.py" "kernel/runner.py"
  click config href "../kernel/config.py" "kernel/config.py"
  click tasks href "../kernel/tasks.py" "kernel/tasks.py"
  click versions href "../kernel/versions.py" "kernel/versions.py"
  click taskcheck href "../kernel/taskcheck.py" "kernel/taskcheck.py"
  click claude_ad href "../adapters/claude_cli.py" "adapters/claude_cli.py"
  click codex_ad href "../adapters/codex_cli.py" "adapters/codex_cli.py"
  click manager href "../sandbox/manager.py" "sandbox/manager.py"
  click base href "../adapters/base.py" "adapters/base.py"
  click winjob href "../sandbox/winjob.py" "sandbox/winjob.py"
  click events href "../log/events.py" "log/events.py"
  click store href "../log/store.py" "log/store.py"
  click viewer href "../viewer/show.py" "viewer/show.py"
  click web href "../ui/web/src/App.tsx" "ui/web/src/App.tsx"
```

## 3. One Claude call, in order

The event types are the real ones from a run (`var/logs/<id>.events.jsonl`). "ours" events
come from the kernel; "agent" events are translated from Claude's stream.

```mermaid
sequenceDiagram
  autonumber
  participant CLI as cli.py
  participant R as kernel/unit_runner.py
  participant S as LocalSandbox
  participant A as claude_cli.py
  participant X as LocalExecutor
  participant C as claude.exe
  participant L as events.jsonl + SQLite

  link R: source @ ../kernel/unit_runner.py
  link S: source @ ../sandbox/manager.py
  link A: source @ ../adapters/claude_cli.py
  link X: source @ ../sandbox/manager.py
  link L: source @ ../log/events.py
  link CLI: source @ ../cli.py

  CLI->>R: run_unit(goal or task, engine)
  R->>L: run_started (header: versions, permissions)
  R->>S: create() + setup(starter, empty for a goal)
  R->>L: sandbox_created, limits_set
  R->>A: run(RunSpec)
  A->>X: start(argv, minimal env, cwd, prompt on stdin)
  X->>C: process in a Job Object
  C-->>A: system/init
  A->>L: session_started (model, tools, permission mode)
  loop until the agent stops
    C-->>A: assistant / user / rate_limit lines
    A->>L: message, thinking, tool_call, tool_result, permission_denied, limit_info
  end
  C-->>A: result
  A->>L: final (turns, cost, usage)
  A-->>R: RunResult (status, session id, tokens)
  opt the audit fails (at most max_rework times)
    R->>L: rework_sent
    R->>A: run(resume the worker session)
  end
  R->>L: run_finished (status)
  R->>S: freeze() then check() (demo tasks: hidden tests)
  R->>L: freeze_done, tests_checked
  R->>S: delete()
  R->>L: sandbox_deleted, run_closed (indexed into SQLite)
```

## 4. Folders

| Folder | What it does now | Filled later by |
|---|---|---|
| `adapters/` | One file per engine (`claude_cli.py`, `codex_cli.py`) plus the shared interface (`base.py`). The only code that builds agent commands | More engines, if any |
| `kernel/` | Runs a task as one unit (`unit_runner.py`: charter, worker, audit, rework, report) from a free-text goal or a demo task. `runner.py` keeps shared helpers (engines, config guard, run ids). `charter.py` (S5 + grounding), `ledger.py` and `guard.py` (S3), `audit.py` (S3\*), `report.py`, `unit.py` (records). `choice.py` (one mode: after the charter each unit's agent chooses work_myself, hand_out, divide, ask_for_help or raise_alarm from the kernel's evidence; kernel code checks the hard limits and logs `unit_choice` / `unit_choice_checked`). Also config, roles, tasks, versions, task-checks | Stage 2+: many units, delegation |
| `sandbox/` | `LocalSandbox` (temp run folder, freeze, check) and `LocalExecutor` (starts processes in a Job Object). `Dockerfile`, `proxy/` and `claude-config/` are TODO stubs | The Docker executor and network proxy (deferred from Stage 0) |
| `log/` | Common event schema (`unit_id`, `call_id`, real turn numbers), append-only JSONL, SQLite index (`runs`, `calls`, `events_index`), `units.py` folds events into a unit | Every stage adds event types |
| `viewer/` | Text rendering for `vsm show` (shared with the UI) | |
| `ui/server/`, `ui/web/` | The workbench UI: runs, run page, tasks, this architecture page | Every stage: "a stage is not done until its features are visible in the UI" (`ui/ROADMAP.md`) |
| `roles/` | Role prompts: `charter.md` (S5), `chooser.md` (S3: the unit's choice of tool), `worker.md` (S1), `reviewer.md` (S3\*) | Stage 2+: roles for more VSM systems |
| `schemas/` | JSON Schemas: `charter.schema.json`, `charter_draft.schema.json` (generated from `kernel/charter.py`; a test keeps them equal) | More as roles report structured results |
| `tasks/` | Demo tasks `demo-01..08`: prompt, starter code, acceptance tests, notes | More tasks |
| `tests/` | pytest: unit tests, fake-executor replays of real streams, live tests (`-m live`); `tests/reference/` holds reference solutions | |
| `docs/` | Plans, reports, real stream samples, this page | |
| `units/` | README only: Stage 1's unit lives in `kernel/unit_runner.py` (one unit needs no package of its own) | **Stage 2+**: unit types, once there are several |
| `vsm/` | README only | **Stages 2–5**: Systems 2, 3, 3\*, 4, 5 |
| `viplan/` | README only | **Stage 3**: the VIPLAN unfolding and role mapping |
| `learning/` | README only | **Stage 6**: learning from the run log |
| `var/` | Run data (git-ignored, kept forever). See below | Grows with every run |

## 5. What happens on disk

**While a run is going** (deleted at the end, so the agent's workspace never lives in the repo):

```
%TEMP%\vsm-runs\<run_id>\
  work\              the agent's folder: starter code, git repo with a "start" commit
  check\             second copy: frozen files + acceptance_tests\ (the agent never sees this)
  pytest_check.ini   our own pytest config for the check (agent-written config can't apply)
  pytest_junit.xml   raw test results, parsed into tests.json
  audit-<round>\     Stage 1: clean copy the auditor's code checks run in (+ audit-<round>-scratch\)
  review-<round>\    Stage 1: clean copy the reviewer reads (it never sees work\ or the transcript)
  agent-tmp\         Codex runs only: the agent's TEMP
var\codex-home\<run_id>\   Codex runs only: per-run CODEX_HOME (a copy of the sign-in + our config)
```

**Kept forever** under `var/` (git-ignored):

```
var\
  logs\
    <run_id>.claude.jsonl   (or .codex.jsonl) the engine's raw output, line for line, never edited
    <run_id>.events.jsonl   our common events for the run: what the timeline shows
    <run_id>\<call_id>.claude.jsonl   Stage 1: one raw file per call (charter, work, review, rework)
  runs\<run_id>\
    header.json     versions (CLI, commits, host), model requested, permissions, limits
    final\          the agent's files as they were when it stopped
    diff.patch      changes against the starter ("start" commit)
    tests.json      acceptance test results: totals and one entry per test case
    charter.json    Stage 1: the grounded charter
    report.json     Stage 1: the upward report
    unit.json       Stage 1: unit state (what `vsm answer` needs to continue a needs_human pause)
  index.sqlite      runs + calls + events_index tables, rebuilt from the JSONL files by `vsm reindex`
```

The JSONL files are the record. The SQLite index is only a convenience: delete it and
`vsm reindex` rebuilds the same rows.

## 6. Stage 1: one trustworthy unit

One run holds one unit. Every box below that talks to a model is a separate **call** (its own
session and raw log) that goes through the Stage 0 loop above: adapter → executor → events.
Limits are checked by code before and after every call; models are never asked to police themselves.

```mermaid
flowchart LR
  G["goal<br/>task prompt"] --> C["S5 charter call<br/>kernel/charter.py"]
  C --> GR{"grounding<br/>source in goal?"}
  GR -- "no source" --> IS["invented scope<br/>removed + logged"]
  GR --> Q{"open<br/>questions?"}
  Q -- yes --> NH["needs_human<br/>pause; vsm answer"]
  NH -. "answer = clarification" .-> C
  Q -- no --> W["S1 work call<br/>kernel/unit_runner.py"]
  W --> CC["S3* code checks<br/>kernel/audit.py"]
  CC -- pass --> RV["S3* fresh reviewer<br/>charter + diff only"]
  CC -- fail --> V{"verdict"}
  RV --> V
  V -- "fail, rounds left" --> RW["S4 rework<br/>resume the work session"]
  RW --> CC
  V -- pass --> RP["S5 upward report<br/>kernel/report.py"]
  V -- "fail, no rounds left" --> RP
  RP --> ACC["hidden acceptance tests<br/>our outside measure"]
  L["S3 ledger + guard<br/>kernel/ledger.py, kernel/guard.py"] -. "before/after every call" .-> W
  L -. refuses .-> RP
  click G href "../kernel/tasks.py" "kernel/tasks.py"
  click C href "../kernel/charter.py" "kernel/charter.py"
  click GR href "../kernel/charter.py" "kernel/charter.py: is_grounded"
  click IS href "../kernel/charter.py" "kernel/charter.py: ground"
  click Q href "../kernel/unit_runner.py" "kernel/unit_runner.py: _charter"
  click NH href "../kernel/unit_runner.py" "kernel/unit_runner.py: answer_unit"
  click W href "../kernel/unit_runner.py" "kernel/unit_runner.py: _work"
  click CC href "../kernel/audit.py" "kernel/audit.py: code_checks"
  click RV href "../roles/reviewer.md" "roles/reviewer.md"
  click V href "../kernel/audit.py" "kernel/audit.py: verdict"
  click RW href "../kernel/audit.py" "kernel/audit.py: rework_prompt"
  click RP href "../kernel/report.py" "kernel/report.py"
  click ACC href "../sandbox/manager.py" "sandbox/manager.py: safe_pytest"
  click L href "../kernel/ledger.py" "kernel/ledger.py"
```

In plain words:

- **S5, charter.** One cheap call (Haiku) drafts the contract with `--json-schema`. Code then
  removes every done check or constraint whose `source` isn't really in the goal (or in a
  human's answer), and fills in what a model must not decide: the budget and the "never" list.
  Open questions stop the unit (`needs_human`); the answer continues the same run.
- **S1, worker.** The Stage 0 worker (Sonnet), given the charter instead of the raw prompt. It
  must write one test per done check (`test_dc<N>_...`) and ends with a structured result.
- **S3\*, audit.** Code checks on a clean copy: the project's tests (isolated pytest), a passing
  test per done check, imports, scope. Only if they pass, a fresh reviewer call (Haiku) sees the
  charter, the final files and the diff (never the transcript) and lists gaps.
- **S4, rework.** A failed audit resumes the worker's own session with the findings, at most
  `max_rework` times (task limits, default 2). Then the unit fails; it never claims done.
- **S3, control.** The ledger adds up every call's cost/turns/time and passes what's left as
  `--max-budget-usd` / `--max-turns` / the timeout; when something is spent the next call is
  refused. The guard snapshots the project before each call and checks the call's write tools
  after it; any outside write fails the unit (`guard_blocked`).
- **Report.** Built from data; the worker's own summary is the only model-written part. If it
  disagrees with the checks, the checks win and `report_mismatch` is logged. The hidden
  acceptance tests run last, as the outside measure of the whole unit.
