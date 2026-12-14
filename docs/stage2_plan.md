# Stage 2 plan: delegation without autonomy

Status: **in progress**. The unit can hand tasks to several parallel workers; it keeps every
decision. One unit only: tasks are never units (task graph ≠ organization graph).

## Files, in build order

### Step 0: Stage 1 leftovers and parallel-safe plumbing
1. `docs/stage1_report.md`: Known gaps no longer lists pytest tampering as open.
2. `kernel/charter.py`: the plan's field names: `transformation` (was `deliverable`), `customer`
   (was `for_whom`), `source_trace` (was `source`). Old names still load (pydantic aliases);
   new charters are written with the new names. Readers (`report.py`, `viewer/show.py`,
   `log/units.py`, the UI's charter card) accept both.
3. `kernel/ledger.py`: thread-safe (`threading.Lock`). `reserve(call_id, usd, turns)` before a
   call, `settle(call_id, cost, tokens, turns)` after it; `left_*` counts reservations as
   spent, so two parallel calls can never be handed the same remaining money.
4. `log/events.py`: one writer: `_write` under a lock (seq numbers stay dense and ordered).
   `EventLog.for_call(call_id, task_id=, worker=)` returns a per-call view with its own turn
   counter, so parallel calls don't share "the current call". `Event` gains optional
   `task_id` and `worker` (old files still load). Each call keeps its own raw log (unchanged).
5. `kernel/unit_runner.py` `_index`: a process-wide lock around index writes (SQLite: one
   writer); a failure is still only a warning.
6. `kernel/guard.py`: `before_call()` returns a token; `after_call(token, ...)`; a block names
   the call, worker and task. New: `ownership_violations(before, after, owns)` for Step 3.
7. `kernel/gate.py`: `UsageGate`: once any call returns `usage_limited`, no new call starts
   (calls already running finish); the unit ends `usage_limited` with partial results.
8. `Ctx.call(...)` (unit_runner): reserve → per-call log view → engine → settle → guard.
   Extra parameters: `tools` (per-worker permission rules), `reserve_usd`, `task_id`, `worker`.
9. Tests: `tests/test_parallel_plumbing.py`, 3 parallel fake calls.

### Step 1: execute or delegate (`kernel/mode.py`)
A rule in code, logged as `work_mode_chosen {mode, reason, inputs}`:
- `--mode execute|delegate|auto` (CLI, API, UI). Forced modes skip the rule.
- `auto`: **delegate candidate** if the task is declared `medium`/`large`, or the charter has
  ≥ `delegate_min_checks` (default 8) done checks **and** names ≥ 3 separate files/modules.
  Otherwise execute. A candidate then needs the planner to find ≥ 2 tasks that can run in
  parallel (graph width ≥ 2); if not, the unit executes ("planner found no parallel parts").

### Step 2: planner and task graph (`kernel/plan.py`)
- Planner: one Sonnet call (`planner` role, read-only), `--json-schema` title `plan`. Each task:
  `id, title, goal, depends_on, owns, reads, interfaces {provides, uses}, done_checks,
  check {test_file, what}, size`. Plus the shared `interfaces` list (name, kind, signature,
  owner task, notes) and `layout` notes.
- Code validation: ids unique; deps exist; DAG (NetworkX); `owns` non-empty, relative, inside
  the folder, **disjoint** (a folder overlaps every file under it): the first S2 rule; each
  task's test file is inside its `owns`; every charter done check covered; ≤ `max_tasks`
  (default 8); provided interfaces have exactly one owner.
- One repair call with the errors; still invalid → execute (logged).
- `taskgraph.json` in the run folder (NetworkX node-link JSON + per-task status), rewritten
  on every status change. `task_*` events carry the same data for the UI.

### Step 3: S2-lite (`kernel/s2.py`)
- Ownership map from `owns`. A worker's tool list has **no bare Edit/Write**: only
  `Edit(./<owned file>)` and `Edit(./<owned folder>/**)` (an Edit rule covers Write).
  Everything else is read-only for it (permission rules, not prompt text).
- After each worker call: diff its workspace against the copy it started from; any change
  outside its `owns` → `guard_blocked {kind: ownership, task, worker}`; the task fails,
  other workers continue. Only owned files are copied back (by the kernel).
- `interfaces.json` (shared notes), written by the kernel from the plan; workers can't edit it
  (it isn't in their workspace's owned set, and the master copy lives in the run folder).
- `need_change` → `interface_proposed`; a small Sonnet call (`decider` role, structured)
  accepts or rejects → `interface_decided`. Accepted: notes updated, the proposer and every
  task that provides/uses that interface and is done or waiting is re-queued (done tasks
  only if they use it). Rejected: the worker's session is resumed once: "keep the original".

### Step 4: workers and packets (`kernel/delegate.py`)
- Fresh, stateless call per task (`task_worker` role: Sonnet). Packet: task goal, its done
  checks (charter text), the test it must write, provided/used interfaces, owned files,
  readable files, charter excerpt (`transformation`, relevant constraints).
- Workspace: a copy of the merged work folder taken when its dependencies are done
  (`<sandbox>/tasks/<task_id>/`). Copy-back: owned files only, under a merge lock.
- `read_outside_packet`: every Read/Glob/Grep target not under `owns ∪ reads` (and not the
  packet's interface file) is logged per file.
- End status `done | failed | need_help | need_change` (schema `task_result`) with
  `failure_cause: missing_context | bad_interface | too_big | tool_problem | other`.

### Step 5: scheduler (`kernel/scheduler.py`)
- A pure state machine: `ready()` / `start(task)` / `finish(task, outcome)`; start order =
  (topological depth, task id); worker lanes W1..Wn = lowest free lane. Same plan + same
  finish order → same starts. Threads only run calls; all decisions happen in one loop thread;
  finishes that arrive together are handled in task-id order.
- Concurrency limit: `engines.yaml` `scheduler.concurrency` (3), task limit `max_parallel`.
- Budget: before a start, reserve `left_unreserved / tasks_not_started` (at least the minimum
  call); not enough → `task_waiting {reason: budget}`; nothing running and still not enough →
  unit `over_budget` with partial results.
- Per-task check (code, Stage 1 safe checks on a merged copy): its test file passes, its
  changed modules import, its tests fail with its owned non-test files emptied. Fail → one
  rework (resume the worker's session; `task_rework` limit). Then failed → dependents
  `blocked` → one replan call (`max_replans`, default 1) for the failed + blocked tasks, else
  the unit fails with a partial report.

### Step 6: integration
All done → the merged folder *is* the work folder → Stage 1 `_audit` (code checks, emptied
deliverable check, fresh reviewer) against the full charter. Fail → each problem becomes a
`fix` task owned by the task that owns the affected file (from the finding's evidence path, the
failing test's file, or the done check's covering task), run through the scheduler; ≤ 2
integration rounds. Then the extended upward report.

### Step 7: load meter (`kernel/loadmeter.py`)
A pure function of the events (so the UI and `vsm show` compute the same numbers live):
manager tokens/cost (planner, decider, replan calls) and their growth vs task count; decisions
(tasks planned, proposals decided, replans, reworks, fix tasks) and per minute; interface
trouble; packet trouble (`read_outside_packet`, `missing_context` failures); parallel gain
(wall time of the delegate phase vs the sum of worker durations); manager/worker cost ratio.
`load_sample` events after each decision give the over-the-run series. Stored in the report and
the index (`runs.work_mode, tasks, workers, parallel_gain, manager_ratio, load_json`).

### Step 8: UI (Astra subagent)
Canvas work-mode DAG inside the unit box; worker lanes; S2 panel; load meter panel; S1–S5
strip shows S2 active; New run mode select; `ui/ROADMAP.md`.

### Step 9: demos, tests, report
Offline tests listed in the brief (`tests/test_delegate.py`, fake engine with `plan`,
`task_result`, `interface_decision` parts). Live: demo-01 auto → execute; demo-04 delegate;
demo-03 delegate. `docs/stage2_report.md`.

## What I think is wrong or risky in the brief
1. **"Delegate if more than N done checks"** alone would delegate demo-01: its charter has 11
   done checks for a one-function task. Size and file count matter more; the planner's graph
   width is the real test. The rule above uses all three.
2. **Per-task checks "on Haiku".** Step 5 defines the per-task check as code (its test + code
   checks). I keep it code-only (no extra model call per task); the Haiku reviewer runs once at
   integration. Cheaper, and the integration audit catches cross-task gaps. Can add a per-task
   Haiku review later if the data says tasks pass locally but fail at integration.
3. **Tests per task vs file ownership.** A task's own test must live in a file it owns, so the
   planner has to give each task its test file; validation enforces it.
4. **demo-04 is one public class (`sharing.Ledger`).** Disjoint file ownership forces the
   planner to split internals into modules (money parsing, split rules, settlement) with
   `Ledger` as a thin facade owned by one task that depends on the others. That's a real test
   of interfaces; if the planner can't do it, we'll see it in the load meter and the report.
5. **Codex workers** can't be fenced per file (their sandbox is folder-level); the ownership
   guard still catches violations after the call. Codex stays optional.
6. **Usage limit "until it clears".** We can't see when a subscription limit resets without
   spending a call. The gate stops new calls; the unit ends `usage_limited` with partial
   results, as in Stage 1 (re-run after the reset).
