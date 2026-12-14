# Stage 2 progress (kept current after each step)

Plan: `docs/stage2_plan.md`. Working rules until Stage 2 is done: continuous run, commit after
each step, push every 2–3 steps; while coding run only affected tests (`--testmon` / `-k`), the
full suite (`-m "slow or not slow"`, tee to `var/last_test.txt`) once before each commit; no
live runs before step 9 (fake engine: `tests/delegate_fakes.py`); step 9 = one small live demo.

## Done
- Step 0 (f82eace): parallel-safe plumbing (ledger reserve/settle, one event-log writer with
  per-call views, one SQLite writer, per-call guard, usage gate); charter field names.
- Step 1 (008004e): `kernel/mode.py` execute/delegate rule, `work_mode_chosen`, `--mode`.
- Step 2 (062e76a): planner + code validation + repair, `taskgraph.json` (NetworkX).
- Test loop (cdc302b): xdist + testmon + slow marker + CI; full suite ~55 s.
- `.gitattributes` (fbce353); `node` limited to running files (3443467).

- Steps 3–6 (one commit; they only work together): `kernel/s2.py` (per-file Edit rules,
  ownership guard, interfaces.json, copy-back with conflict check, per-task code check, decider
  prompt), `kernel/scheduler.py` (pure state machine, lanes W1..), `kernel/delegate.py`
  (packets, stateless workers in own workspaces, read_outside_packet, rework ×1, block →
  replan ×1, need_change → decider → requeue, integration audit → fix tasks ≤ 2 rounds,
  report `delegation`). 14 new offline tests (`tests/test_delegate.py`); full suite 212 passed.

- Step 7: `kernel/loadmeter.py` (pure function of events; manager vs worker tokens/cost,
  decisions + per minute, interface + packet trouble, parallel gain, manager ratio, series from
  `load_sample` after each decision); `task_status` events; fold keys `tasks`, `lanes`, `s2`,
  `integration`, `load` (the UI contract); index columns work_mode/tasks/workers/parallel_gain/
  manager_ratio/load_json; report `delegation.load`; `vsm show` tasks + load lines.
  UI fixture `ui/web/src/fixtures/stage2_delegate_run.json`; demo home `var/stage2-demo-home`
  (made by `var/make_fixture.py`).

- Step 8 (Astra): canvas work-mode DAG (status, worker, cost, check, rework/fix badges,
  click → packet/runs/timeline/checks/merged files/outside reads), worker lanes, S2 panel,
  load meter panel with series chart, S2 lit in the S1–S5 strip, New-run mode select,
  `ui/ROADMAP.md`. vitest 28/28; screenshots in `docs/screenshots/stage2/`.

- Step 9 (f4a363e): live demo 2de459f0 done ($0.12); `docs/stage2_report.md`; load meter counts
  cached input as context.

- Audit fixes (one commit):
  - B1 escape watch (`kernel/guard.py` EscapeWatch): kernel manifest of work, changed only by
    copy-back under the merge lock; checked after every task call, around every candidate copy,
    check and copy-back, and around each audit. Also var/runs/<id> (taskgraph.json and
    interfaces.json must equal what the kernel last wrote) and var/logs/<id>* (append-only).
    A mismatch → guard_blocked kind=escape naming every call/check since the last clean check.
    The decider and replanner read a copy of work. The old merge-conflict test now expects the
    escape (both running calls named), not a conflict that blames T1.
  - B2 ownership by folder (`covers`); test with a task owning `tests/text/`.
  - S1 a worker that says failed always gets the check: pass → done + report_mismatch; fail →
    the rework round (the 20:12 fix only covered "failed but wrote files").
  - S2 exact `python -m pytest -q <test>` in the packet; exact `| tail -n 30`-style forms allowed.
  - S3 validation: a task may read only its own and its ancestors' files; planner + packet told.
    (New; the 20:12 fix was only the cross-task done-check rule.)
  - S4 check on a candidate (merged copy + the task's files); copy back only on pass.
  - S5 accepted interface change marks running users stale; requeued when they return
    (`task_requeued`).
  - S6 fix rounds: a failed fix task neither blocks nor replans; the next audit decides.
  - S7 per-call `manager_calls` (context tokens, tasks in the plan then); context was done before.
  - S8 tests: budget out mid-graph, folder ownership, worker-run and check-run escapes, var/
    escapes, failed claim with passing code, failed claim with no code, running-task interface
    change, failed fix task.
  - S9 live Haiku fence test `tests/test_live_fence.py::test_a_task_workers_per_file_edit_rules_deny_unowned_files`
    (marked live, not run: no live runs except the final demo re-run).
  - Minor: the load meter reads only new log lines; decider label (ACCEPTED/REJECTED, `decision`);
    5 delegate runs back in the default test run.

- Live re-run 1623e7fc: done, $0.115, no denials, no false escape alarms.

- S9 live fence test run once: passed (Haiku, 8 s). S4 test strengthened (BROKEN marker never
  reaches work; T2 merged once, after the passing check).
- Known cost: an honest-fail worker that wrote nothing still gets the check, then one extra
  rework call (S1). Fine for now.

## Stage 2 closed. Next: Stage 3 (docs/stage3_progress.md).

## Open issues
- need_help in delegate mode doesn't pause for a human: the task fails with cause
  missing_context (replan/fix can recover). Pausing mid-parallel-run is left for later.
- A rejected interface proposal re-runs the task fresh with a note (not a resumed session).
- The escape watch sees work, var/runs/<id>, var/logs/<id>* and the project; not the rest of the
  disk, and not a sibling task's own owned files in its copy (a change to a sibling's unowned
  file is caught by that task's ownership diff, which names everyone running then).
- Codex workers share one CODEX_HOME per run: parallel Codex task workers aren't safe (Claude is the default).
