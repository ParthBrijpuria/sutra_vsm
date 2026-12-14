# Stage 2 report: delegation without autonomy

The unit can now hand tasks to several parallel workers and keep every decision itself.
There are no child units: tasks are never units (that comes in Stage 3).
Plan: [stage2_plan.md](stage2_plan.md). Step-by-step log: [stage2_progress.md](stage2_progress.md).

## What was built

| Step | What | Where |
|---|---|---|
| 0 | Parallel-safe plumbing: ledger reserve/settle, one event-log writer with per-call views (task, worker, own turns), one SQLite writer, per-call guard, usage gate; the plan's charter field names (`transformation`, `customer`, `source_trace`; old names still load) | `kernel/ledger.py`, `log/events.py`, `log/store.py`, `kernel/guard.py`, `kernel/gate.py` |
| 1 | Execute or delegate, by a rule in code, logged as `work_mode_chosen` with reason and inputs; `--mode execute\|delegate\|auto` | `kernel/mode.py` |
| 2 | Planner (one Sonnet call, `--json-schema`). Code validates the plan: DAG, deps exist, disjoint ownership, test file owned, charter coverage, ≤ 8 tasks, one provider per interface. One repair call, else execute. `taskgraph.json` (NetworkX) | `kernel/plan.py`, `kernel/delegate.py` |
| 3 | S2-lite. Edit rules only for owned files (no bare Edit/Write); an ownership guard per task; `interfaces.json` read-only for workers; `need_change` → Sonnet decider → `interface_proposed` / `interface_decided` → requeue | `kernel/s2.py` |
| 4 | Fresh, stateless task workers with narrow packets, each in its own copy taken when its deps are done. Owned files are copied back under a lock, and a conflict is a loud bug. `read_outside_packet`. End statuses and failure causes | `kernel/delegate.py` |
| 5 | Scheduler as a pure state machine. Concurrency 3, lanes W1.., deterministic starts, a budget share reserved per start (or `task_waiting`). Per-task code check with 1 rework. A failure blocks its dependents, then 1 replan | `kernel/scheduler.py` |
| 6 | Integration: Stage 1 audit on the merged result. Failures become fix tasks for the owning task (≤ 2 rounds). The report's `delegation` section | `kernel/delegate.py`, `kernel/report.py` |
| 7 | Load meter: manager vs worker tokens and cost, decisions and decisions per minute, interface trouble, packet trouble, parallel gain, manager ratio, plus a series from `load_sample`. It is stored in the report and the index | `kernel/loadmeter.py` |
| 8 | UI (design subagent). Canvas DAG with task inspector, worker lanes, S2 panel, load meter panel, S2 lit in the strip, New-run mode select | `ui/web/src/components/Delegation.tsx`, screenshots in `screenshots/stage2/` |

## Tests

- 216 offline tests pass (fake engine, 3 parallel workers). The full suite takes about 35–75 s with xdist; CI runs it on windows-latest.
- Delegate cases covered: parallel run, ownership block, reads outside the packet, interface change accepted and rejected, task rework, block + replan, fix tasks, determinism, budget waiting, usage limit, merge conflict, need_help, a worker that gives up on working code, and the load meter.

## Live demo (one small goal, Sonnet workers)

Goal: a package `kit` with `money.py`, `text.py` and `report.py`, run with `--mode delegate`.

**First run, 51b044f9: failed.** It showed two real problems:
1. T1 wrote correct code, but its `cd <abs path> && pytest` call was denied, and it reported "failed (tool_problem)". The kernel never checked its files.
   - **Fix:** if a worker says failed but wrote its owned files, the kernel's check decides (checks win, as in Stage 1).
2. The planner gave a cross-task done check ("all three modules import") to the first task, which can't pass it before the others exist.
   - **Fix:** a planner rule says such checks go to a task that depends on all the others.
   - The worker role now also says: no `cd`, no absolute paths, no shell redirects.

**Second run, 2de459f0: done**, $0.12 of $2.
- T1 and T2 ran in parallel on W1 and W2; T3 ran after T1.
- Every task check passed on the first try, and the integration audit passed in round 0 (8/8 tests, reviewer clean).

Load meter for that run:
- 3 decisions.
- Manager: 1 planner call, 9.1k tokens, $0.025.
- Workers: 3 calls, $0.091.
- Manager/worker cost ratio 0.28.
- Parallel gain 1.08: 29.5 s of worker time in 27.3 s of wall time. The per-task checks run serially after each call and eat most of the gain on a job this small.
- 0 reads outside packets, 0 interface proposals.

The live run also exposed one load-meter flaw: `context_tokens` counted only fresh input, while live context is mostly cache reads. It now counts cache reads and writes too.

## Not done / open

- **Only one small live demo was run**, per the speed directive. The brief's demo-04 delegate, demo-01 auto (must choose execute) and demo-03 delegate are covered offline only; run them live next.
- **need_help in delegate mode doesn't pause for a human.** The task fails with cause `missing_context`, and the replan or fix tasks have to recover.
- **A rejected interface proposal re-runs the task fresh**, with a note, rather than resuming its session.
- **Parallel Codex workers share one CODEX_HOME per run.** Claude is the default.
- **Parallel gain is small when per-task checks dominate.** Checking a task in its own copy without waiting would recover some of it.
