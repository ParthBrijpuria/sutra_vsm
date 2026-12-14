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

## Next
- Step 9: one small live demo, `docs/stage2_report.md`.

## Open issues
- need_help in delegate mode doesn't pause for a human: the task fails with cause
  missing_context (replan/fix can recover). Pausing mid-parallel-run is left for later.
- A rejected interface proposal re-runs the task fresh with a note (not a resumed session).
- Codex workers share one CODEX_HOME per run: parallel Codex task workers aren't safe (Claude is the default).
