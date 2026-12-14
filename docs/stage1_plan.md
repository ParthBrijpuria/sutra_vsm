# Stage 1 plan: one trustworthy unit

Status: **done**. See [`stage1_report.md`](stage1_report.md) for results, real costs and known gaps. After it landed, plain mode was removed at the user's request (only the latest stage runs) and free-text goals were added (`vsm run "goal"`); old runs still replay.

## Decisions up front

- **Unit mode is the default.** `vsm run --task demo-01` runs a unit, and `--plain` keeps the Stage 0 single agent.
  - Why: from now on every task should be done by a unit, because a unit is the building block later stages copy.
  - Plain mode stays for comparisons and as a fallback.
  - The UI's New run dialog gets the same switch.
- **One run = one unit (for now).**
  - The events file stays `var/logs/<run_id>.events.jsonl`, one per run, so reindex and the UI keep finding runs the same way.
  - Each *call* gets its own raw log, `var/logs/<run_id>/<call_id>.<engine>.jsonl`, and its own engine session.
- **Unit state is rebuilt from events.** `unit.json` and `report.json` in `var/runs/<id>/` are convenience copies; the events are the source of truth, like Stage 0.

## Files, in build order

### Step 0: close the two holes
1. `sandbox/manager.py`: one `safe_pytest()` used by every test run the kernel makes (the hidden acceptance check now, the auditor's own-test check in Step 4).
   - It runs `python -I -m pytest`. `-I` means no current directory on `sys.path`, no `PYTHON*` variables and no user site, so an agent-written `pytest.py` or `sitecustomize.py` can't shadow anything.
   - Our ini sits outside the copy and sets `pythonpath = <copy>`, so the code under test is still importable. pytest itself is imported before that path is added.
   - `--noconftest` and `-p no:cacheprovider` stay.
2. `adapters/claude_cli.py`: the fence.
   - `--settings` adds `permissions.blockReadsOutsideWorkingDirectories` and `blockWritesOutsideWorkingDirectories` (Claude Code ≥ 2.1.314; we have 2.1.346).
   - Bare `Read`/`Edit`/`Write` are no longer *allowed*. The adapter turns them into path rules: `Edit(./**)`, which covers Write. Reads in the working folder need no rule in `dontAsk`.
   - A deny rule `Read(//c/…/sutra-vsm/**)` covers the project folder, where `tests/reference/` and `tasks/*/acceptance_tests/` live. It is passed in as `RunSpec.deny_read`, so the adapter stays config-free.
   - Path syntax is from the official permissions page: `//` means absolute, and Windows paths become `/c/...`.
3. `engines.yaml`: Bash narrowed from `Bash(python *)` to:
   - `Bash(python -m pytest*)` and `Bash(pytest*)`;
   - `Bash(git status*)`, `Bash(git diff*)`, `Bash(git log*)`, `Bash(git add*)`, `Bash(git commit*)`, `Bash(git show*)`.
   Running ad-hoc scripts is no longer allowed. Testing is how the worker checks its work, and a test file can do anything a script can (see "gaps" below).
4. Tests:
   - `tests/test_safe_pytest.py`, offline: an agent-written `pytest.py`, `conftest.py` and `sitecustomize.py`, each trying to fake a pass, don't change the result.
   - `tests/test_live_fence.py`, live, quota: a Write outside the run folder is blocked; a Read of `tests/reference/` is blocked; normal work inside still succeeds.
   - Updates to the existing command-building tests.

### Step 1: units and calls
5. `log/events.py`: `Event.call_id`. `unit_id` is already there.
   - `turn` becomes the real turn number inside a call: it goes up by one each time the model starts a new response after tool results. Kernel events have turn 0.
   - Old Stage 0 files still load, because the new fields are optional.
   - New kernel event types are added to `OUR_EVENTS`.
6. `adapters/base.py`: `RunSpec.call_id`, which is the session ID and the raw-log name, plus `deny_read`. The Claude and Codex adapters write `log_dir/<run_id>/<call_id>.<engine>.jsonl` when `call_id` is set. They keep the old path when it isn't, so plain runs are byte-for-byte as before.
7. `kernel/unit.py`: `Unit` and `Call` records (pydantic) and `UnitStatus`.
8. `log/store.py`:
   - a `calls` table (run_id, call_id, unit_id, purpose, round, engine, model, session, cost, tokens, turns, status);
   - `runs` gains `mode` and `unit_status`;
   - rebuilt by `vsm reindex` from the events alone.
9. `viewer/show.py`: groups steps under a call header line, adds a `--call` filter, and adds a unit footer (charter, verdict, spend vs budget). Old runs render as before.
10. `ui/server/app.py`:
    - `/api/runs/{id}` also returns `unit` (folded from events) and `report`;
    - `/raw?call_id=` returns one call's raw log;
    - `POST /api/runs/{id}/answer` sends the answer to needs_human questions.
    No process starting here.

### Steps 2–6: the unit loop (`kernel/unit_runner.py` plus small modules)
11. `kernel/charter.py` (S5):
    - the `Charter` pydantic model; `schemas/charter.schema.json` is written from it, and a test keeps them equal;
    - the grounding check, which removes `done_checks` and `constraints` whose `source` isn't in the goal (fuzzy) and logs `invented_scope`;
    - the needs_human rule.
    `roles/charter.md` is the charter writer's prompt.
12. `kernel/ledger.py` (S3): spend so far, plus `remaining()` → `--max-budget-usd` and the time left. It refuses a call when nothing is left.
13. `kernel/guard.py` (S3): runs after each call.
    - It snapshots the guarded folders (the project, minus `var/` and `.venv`).
    - It scans the call's tool calls for successful writes outside the run folder.
    - Any hit → `guard_blocked`, and the unit fails.
14. `kernel/audit.py` (S3*): the code checks and the fresh reviewer (`roles/reviewer.md`), producing a verdict.
15. `kernel/report.py`: the upward report, built from data. The 2–3 line summary is the worker's own final summary, so no extra model call is made. If it disagrees with the checks, the checks win and `report_mismatch` is logged.
16. `kernel/unit_runner.py`: `run_unit()`, which runs charter → (needs_human stop | work → audit → rework ≤ N) → report → freeze → hidden acceptance. It also has `answer_unit()` to continue a paused unit.
    `kernel/runner.py` keeps `run_task()` for `--plain`, plus the shared helpers.
17. `kernel/tasks.py`: `TaskLimits.max_rework` (default 2) and `unit_timeout_s`.
18. `engines.yaml`: `charter` (haiku), `reviewer` (haiku) and `worker` (sonnet). Any of them can be switched to Codex by changing `engine:`.
19. `cli.py`:
    - `vsm run [--plain]`;
    - `vsm answer <run> "<text>"`;
    - `vsm show --call <id>`.

### Step 7: UI
20. Delegated to the design subagent (GPT-6.3 Astra, medium), given the event contract written down here:
    - the Unit view: charter card, calls lane, audit panel, budget bar, report card and needs-human banner;
    - the Canvas view (React Flow + ELK);
    - `ui/ROADMAP.md`;
    - a smoke test on a saved Stage 1 run (`ui/web/src/fixtures/stage1_run.json`, saved from a real run).

### Step 8: demos and tests
21. Offline tests in `tests/test_unit.py`, using a scripted fake engine with no quota:
    - a false "done" claim;
    - overspend;
    - an outside write;
    - invented scope;
    - the report disagreeing with the tests;
    - needs_human and its answer;
    - Stage 0 replay.
22. Live: demo-01, 02, 03 (a gap caught, then fixed) and 08 (needs_human → answer). Then `docs/stage1_report.md`.

## Event contract (new kernel events, all carry `unit_id`; call events also carry `call_id`)
| type | when | key data |
|---|---|---|
| `unit_started` | after `run_started` | goal, budget {usd, turns, time_s}, max_rework |
| `call_started` | before each engine call | call_id, purpose (`charter`/`work`/`review`), round, engine, model, budget_left_usd, resumes (call_id) |
| `call_finished` | after each engine call | call_id, status, cost_usd, tokens, turns, duration_s, session_id, structured |
| `charter_set` | charter accepted | charter (full) |
| `invented_scope` | grounding removed items | removed [{kind, text, source}] |
| `needs_human` | open questions | questions [...] |
| `human_answer` | answer received | answer |
| `worker_result` | worker's structured result | status, summary, claims |
| `check_result` | each code check | name, passed, detail |
| `review_findings` | reviewer done | findings [{what, evidence, severity}] |
| `audit_verdict` | after checks + review | passed, round, reasons |
| `rework_sent` | findings sent back | round, findings |
| `guard_blocked` | any S3 block | reason, kind (`budget`/`outside_write`/`time`/`turns`), detail |
| `report_mismatch` | summary vs checks disagree | claimed, actual |
| `unit_report` | end of unit | report (full) |
| `unit_finished` | end of unit | status |

## What I think is wrong or needs adjusting in the brief

1. **"Run the unit's done checks" in code.** Done checks are short test *ideas* in words; code can't run words. So the worker is told to add one test per done check, named `test_dc<N>_…`. The code check then requires that a passing test exists for every done check, in the clean copy. The reviewer judges whether those tests really check the idea. Without this, done checks would only be checked by a model.
2. **The charter's budget is set by code, not written by the model.** The budget comes from the task's limits and `engines.yaml`. A model choosing its own budget is a prompt-based control, which the ground rules rule out. The budget is still shown in the charter. The same goes for `decision_rights.never`: a fixed list from code, merged with what the model writes for "may decide" and "must ask".
3. **Charter cost on tiny tasks.** For demo-01, charter + review on Haiku may cost close to the work call. We'll report it; we won't hide it.
4. **The upward report's summary.** The only model-written part reuses the worker's final summary, which adds no call. A separate summarising call would cost money, and it would be a model grading itself.
5. **Bash fencing isn't a security boundary on Windows.** The docs say Bash rules are fragile, and Claude's own sandbox doesn't run on native Windows (only macOS, Linux and WSL2). `python -m pytest` runs agent-written test code as me, and that code can do anything.
   - What we have: narrow Bash rules, file-tool fences, and the after-call guard, which *detects* outside writes in guarded folders and fails the unit.
   - The real wall is the Docker executor, which is still a TODO. This is a known gap, not a solved one.
6. **Faked pytest, the deeper version.** `-I` stops shadowing. But the code under test is still imported into the same process as pytest, so it could tamper with pytest at import time. That's hard to do *blind*, because the acceptance tests are hidden. Fully closing it needs a separate process per test or a separate reporter. This is a known gap.
7. **The demo-06 follow-up (`change.md`).** In unit mode the change becomes part of the goal ("then also: …"). Real mid-run requirement changes are S4 work for a later stage. `--plain` keeps the Stage 0 behaviour.
8. **A real gap on demo-03.** We can't force a live worker to leave a gap. If no live run shows one, we use a planted gap: a run option that makes the first work round skip one done check. That is labelled clearly in the report.
