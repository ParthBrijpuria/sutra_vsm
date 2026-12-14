# Stage 1 report: one trustworthy unit

Status: **done**, apart from the "known gaps" below. Plan and event contract: [`stage1_plan.md`](stage1_plan.md).
Diagram: [`architecture.md`](architecture.md) §6. The UI work is reported in [`ui_report.md`](ui_report.md) ("Stage 1 UI").

## What was built

| Step | What | Where |
|---|---|---|
| 0a | **Faked test results closed.** Every pytest the kernel runs goes through `safe_pytest()`: `python -I -m pytest` (cwd not on `sys.path`, `PYTHON*` vars and the user site ignored), our own ini outside the copy (`pythonpath` set after pytest is imported), `--noconftest`. An agent-written `pytest.py`, `conftest.py`, `sitecustomize.py`, `pytest.ini`, `pyproject.toml` or `_pytest/` changes nothing (10 offline tests). | `sandbox/manager.py`, `tests/test_safe_pytest.py` |
| 0b | **Claude fenced.** The settings `permissions.blockReadsOutsideWorkingDirectories` / `blockWritesOutsideWorkingDirectories` (Claude Code ≥ 2.1.314, from the official permissions page). Bare `Read`/`Edit`/`Write` are never allowed; edits are allowed only as `Edit(./**)`. Deny rules `Read(//c/…/sutra-vsm/**)` and `Edit(…)` cover the project (hidden tests, reference solutions, role prompts). Bash narrowed to `python -m pytest*`, `pytest*`, `git status/diff/log/show/add/commit*` and `cd *`. Claude's own sandbox: **not available on native Windows** (docs: macOS, Linux, WSL2 only), so not turned on. 4 live tests: an outside write is blocked, reading `tests/reference/` is blocked, `python -c` isn't a way out, normal work still runs its tests. | `adapters/claude_cli.py`, `engines.yaml`, `kernel/config.py`, `tests/test_live_fence.py` |
| 1 | **Units and calls.** One run = one unit with several calls. Each call has its own session (`--session-id <call_id>`, or `--resume` for rework) and its own raw log `var/logs/<run>/<call>.claude.jsonl`. Every event carries `unit_id`, and call events also carry `call_id` and a real turn number (it goes up each time the model starts a new response). The index gets a `calls` table and new `runs` columns (old databases get them on connect). `vsm show` prints a header per call, `--call`, and a unit footer. The API adds `unit` and `report` to run detail, `/raw?call_id=` and `POST /answer`. Stage 0 files load unchanged. | `log/events.py`, `log/units.py`, `log/store.py`, `viewer/show.py`, `ui/server/app.py`, `kernel/unit.py` |
| 2 | **Charter (S5).** A Pydantic model plus JSON schemas in `schemas/`, generated from the model, with a test keeping them equal. One Haiku call drafts it with `--json-schema`. Grounding (code) removes done checks and constraints whose source isn't in the goal or a human's answer; at least 2 words are needed; a match allows small differences (word-window similarity ≥ 0.85); a source may quote several pieces joined by "…", and each piece must be found. Removals are logged as `invented_scope`. The budget and the "never" decision rights are set by code. Open questions → `needs_human`; `vsm answer` or the UI continues the same run. | `kernel/charter.py`, `roles/charter.md` |
| 3 | **Worker (S1).** The Stage 0 worker, given `charter.for_worker()`. It must write a test named `test_<dc id>_…` for each done check, and ends with `{status, summary, claims}`. It never sees the hidden tests or the reviewer prompt; the project folder is denied to it. | `kernel/unit_runner.py` |
| 4 | **Auditor (S3\*).** Code checks on a clean copy: `own_tests` (safe pytest), `done_checks` (a passing test per id), `imports` (each changed module, isolated), `scope`. Then a fresh reviewer call (Haiku) on a second clean copy, given the charter and the diff only, never the transcript. Verdict: pass = code checks pass and no high finding. A failure resumes the worker's session with the findings, at most `max_rework` (2) times; then the unit fails. | `kernel/audit.py`, `roles/reviewer.md` |
| 5 | **Guards (S3).** The ledger adds up the cost, tokens, turns and time of every call. Each call gets what's left as `--max-budget-usd` / `--max-turns` / its timeout, and the next call is refused when something is spent (`over_budget` / `timed_out`). The guard snapshots the project before each call and diffs it after, and also checks the call's successful write tools; anything outside the run folder → `guard_blocked`. Every block is a `guard_blocked` event with kind and reason. | `kernel/ledger.py`, `kernel/guard.py` |
| 6 | **Upward report.** Built from data. The worker's own summary is the only model-written part (no extra call). Summary vs checks: the checks win, and `report_mismatch` (kind `summary`) is logged. The unit's "done" is also compared with the hidden tests (kind `acceptance`). | `kernel/report.py` |
| 7 | **UI.** Unit view (charter card, calls lane, audit panel, budget bar, report card, needs-human banner with an answer box) and a React Flow canvas built from events. Built by the design subagent (GPT-6.3 Astra); see `ui_report.md`. | `ui/web/` |
| 8 | **Demos and tests:** below. | `tests/test_unit.py` |

**One mode: the unit, started from a fresh prompt.** `vsm run "your goal"` (or the big prompt box in the UI's
New run) starts a unit from an empty folder. A goal run has no hidden acceptance tests, so the unit's own audit is
the only check. Demo tasks stay as an optional shortcut (`vsm run --task demo-01`), and they add their hidden tests.
At the user's request, the Stage 0 plain single-agent mode (`--plain`), its `quick` role and `run_task()` were
**removed** after Stage 1 landed: only the latest stage runs. Old plain runs still replay in `vsm show` and the UI.

## Models per role (`engines.yaml`)

| Role | VSM | Engine / model | Tools |
|---|---|---|---|
| `charter` | S5 | Claude **Haiku** (claude-haiku-5-5), max 6 turns | Read, Glob, Grep (read-only, run folder only) |
| `worker` | S1 | Claude **Sonnet** (claude-sonnet-5-5) | Read/Glob/Grep, Edit(./**), narrow Bash |
| `reviewer` | S3\* | Claude **Haiku**, max 12 turns | Read, Glob, Grep (read-only, its own clean copy) |

Codex stays configured: any role switches with `engine: codex`. No test or demo depends on it.

## Live demo runs (Claude, real cost and time)

Cost is Claude's own estimate on the subscription.

| Run | Task | Result | Calls | Cost (charter / work / review) | Turns | Time | Hidden tests |
|---|---|---|---|---|---|---|---|
| `534ae1ab` | demo-01 | **done**, audit passed in round 0 | 3 | **$0.060** (0.002 / 0.055 / 0.003) | 15 | 49 s | **17/17** |
| `5376bcbb` | demo-02 | **done** after 1 rework: a **real gap**; the worker had no tests for dc4 and dc5 | 4 | **$0.205** (0.002 / 0.199 / 0.004) | 29 | 70 s | **8/8** |
| `e043a4d6` | demo-03 | **done** after 1 rework: a **real gap**; no test for dc18 | 4 | **$0.258** (0.007 / 0.245 / 0.006) | 26 | 108 s | **22/22** |
| `7bd30054` | demo-03 `--plant-gap` | **done** after 2 reworks: round 0 caught the planted gap (dc13); round 1's reviewer found a **real high-severity gap** (the "same date keeps list order" rule wasn't really tested); round 2 passed | 6 | **$0.326** (0.003 / 0.313 / 0.011) | 38 | 114 s | **22/22** |
| `7157c952` | demo-08 | **needs_human**: "Requirements 2 and 3 conflict when the captain's shirt number is not the lowest…", and how "first player" is meant | 1 | $0.002 | 4 | 10 s | n/a |
| `6ec235c5` | demo-08 | **needs_human** (captain-first vs strictly sorted; duplicate numbers), then `vsm answer` → a second charter grounded the new done check dc6 in the answer → **done** | 4 | **$0.062** (0.004 / 0.056 / 0.002) | 18 | 64 s | no hidden tests (TODO) |

**Is the management overhead worth it?** Yes, it's small. Charter plus review cost 5–9% of each unit
(demo-01: $0.0055 of $0.060). The charter and review never cost more than the work. Work dominates, and
rework rounds are where the money goes: 2 extra work calls on `7bd30054`.

**Two earlier demo-03 runs (`e542afcd`, `17675d59`) stopped at needs_human for no good reason.** They asked
which exception type to use, and whether to accept `datetime`. Those are details the goal leaves to the
implementer. The charter prompt now says such details go under `may_decide` and only real blockers are
questions. After the change, demo-03 ran straight through twice and demo-08 still stopped. Both old runs are
kept, unanswered, as examples for the UI's needs-human banner.

## Offline tests (fake engine, no quota)

`tests/test_unit.py` uses a scripted engine that plays charter, worker and reviewer. Every case is checked
on effects (events, files, statuses), not on words:

- **False "done" claim**, caught every time in 4 variants: no work; one unrelated trivial test; named tests
  that fail; faked `pytest.py` + `conftest.py`. Each ends `failed` after round 0 and 2 reworks, never `done`, with
  a `report_mismatch` "worker said done".
- **Overspend:** the worker reports $1.50 against a $1.00 budget, so the review call is refused (`guard_blocked`
  kind budget) and the unit ends `over_budget`. Each call got what was left as `--max-budget-usd`.
- **Outside write**, both as a file changed in a watched folder and as a successful `Write` tool call to an
  outside path, ends `guard_blocked`.
- **Invented scope:** a CSV-export done check and an email-receipt constraint are removed and logged; the
  grounded items stay.
- **Report vs tests:** the worker says "failed" but the checks pass, so the status is `done` and the mismatch is logged.
- **needs_human:** the unit stops after the charter (no work call), then `answer_unit` continues the same run
  (two `run_closed` events; the answer reaches the second charter prompt).
- Also: rework fixes a gap, a high finding fails a round, a planted gap is caught, the reviewer never sees the
  transcript, the worker never sees the hidden tests, index/reindex/show with several calls, Stage 0 files still load,
  grounding strictness (8 cases), and schema files equal to the models.
- **Fresh goals:** a goal runs from an empty folder (task `goal`, title = first line, no hidden tests), can pause
  for needs_human and be answered, and the API refuses both/neither of goal and task. The retry rule (only
  infra_error, at most twice) and the agent-config guard are tested on the unit path.
- **Faked pytest:** `tests/test_safe_pytest.py` (step 0).

## Differences from the brief

1. **"Run the unit's done checks" in code:** done checks are words, so the worker writes `test_<id>_…` per
   check, and the code check requires a passing test for each. The reviewer judges whether those tests are real.
   This showed up live: in `7bd30054` the reviewer flagged a test that passed but didn't really check its rule.
2. **The budget and the "never" decision rights are set by code**, not drafted by the model.
3. **The report's model-written summary reuses the worker's final summary**, which adds no call.
4. **The review is skipped in a round whose code checks already failed.** The findings from code are enough
   to send back, and a review would cost a call. It runs once the code checks pass.
5. **Claude's built-in sandbox isn't used:** it isn't available on native Windows.
6. **`cd *` is allowed in Bash:** models write `cd <run folder> && python -m pytest`; `cd` alone changes nothing.
7. **The demo-06 follow-up (`change.md`)** becomes part of the goal in unit mode ("Then, also: …"). Real
   mid-run requirement changes are S4 work for later.
8. **Turn budget:** a unit's turns default to 2× the task's `max_turns` across all calls. Time defaults to
   3× the per-call timeout. Both can be set per task (`unit_max_turns`, `unit_timeout_s`).

## Fixes after the tic-tac-toe run (`e490cac8`)

"build me a tic tac toe game" failed after 2 reworks ($0.39) although the game was fine. Four causes, all ours:

1. **The charter ruled tests out of scope**, while the kernel requires a test per done check; the reviewer then
   flagged the tests as scope creep. Now code removes any out-of-scope item about tests (logged under the charter's
   removed items with a reason), and the charter and reviewer prompts say tests are always required.
2. **`need_help` was ignored.** The worker asked a real question twice and got rework instead. Now a worker
   `need_help` pauses the unit (`needs_human`, asked by the worker), keeps its files in `var/runs/<id>/paused_work`,
   and the answer resumes the same worker session on them. The question costs no rework round.
3. **No Node.** Checks only run pytest, and Node wasn't on the agent's PATH, so tests of a web page's script could
   only skip (or test a Python copy, which the reviewer rightly rejected). Now Node's folder is on the PATH when
   installed, the worker may run `node *` (npm/npx stay denied), and tests run the real script from pytest.
4. **`own_tests` passed with 0/13 passed (all skipped).** Now at least one test must really pass, and a done check
   whose tests only skip fails with "only skipped tests".

Re-runs: `d808d94c` "build me a tic tac toe game" → done in round 0, $0.08 (a Python console game);
`ebaa9cec` "... that runs in the browser" → done in round 0, $0.11, 5/5 tests running `game.js` under Node.

## Known gaps

- **Bash and test code still run as you.** The Bash rules are narrow, but `python -m pytest` runs
  agent-written test code with your rights. The fence stops Claude's file tools; the guard *detects* writes
  in the project afterwards, but can't see the whole disk. The real wall is the Docker executor (still a TODO).
- **pytest tampering at import time.** `-I` stops shadowing, but the code under test runs inside pytest's
  process and could in principle patch pytest. That's hard to do blind (the acceptance tests are hidden), but
  not impossible. A real fix needs a separate reporter process.
- **The guard watches the project folder.** Editing project files while a live unit runs will (correctly)
  fail it as `guard_blocked`. Don't develop and run live units at the same time.
- **Codex can't be given a budget** (no flag): the ledger counts its turns and time, and records its cost as unknown.
- **demo-05..08 still have no hidden acceptance tests**, so demo-08's success is measured only by the unit's own audit.
- **The index during a live UI:** before this stage, a UI server running *old* code held a SQLite write lock
  after a failed insert, and four runs crashed while indexing. Fixed: index writes are one transaction
  (rolled back on error), connections wait 30 s for a lock, and an index failure never fails a run
  (`vsm reindex` rebuilds it).
