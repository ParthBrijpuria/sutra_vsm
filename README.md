<img src="assets/icon.svg" width="64" height="64" alt="">

# sutra_vsm

Created in [T3 Code](https://t3.codes).

A self-organizing multi-agent system built on Stafford Beer's Viable System Model. **Stage 0 ("the workbench")**
covers the sandbox, engine adapters, event log, run viewer and demo tasks ([plan](docs/stage0_plan.md),
[report](docs/stage0_report.md)). **Stage 1 ("one trustworthy unit")** turns "one agent does a task" into a unit
that understands what it was asked, works within hard limits, gets checked independently and reports back honestly
([plan](docs/stage1_plan.md), [report](docs/stage1_report.md), [architecture](docs/architecture.md)).
**Stage 2 ("delegation without autonomy")** lets the unit hand tasks to several parallel workers while it keeps
every decision ([plan](docs/stage2_plan.md), [progress](docs/stage2_progress.md)).
Only the latest stage runs: type a goal (CLI or the UI's New run) and a unit starts from an empty folder.
A rule in code picks the work mode (`--mode auto`, the default; or `execute` / `delegate`) and says why.

### How Stage 1 maps to the VSM

| Part | VSM role | Built as |
|---|---|---|
| Charter | S5, identity: what this unit is for | One Claude call (Haiku) + code grounding checks |
| Worker | S1, operations: doing the work | Claude runs (Sonnet), the Stage 0 worker |
| Budget and limits | S3, control | Plain code in the kernel: ledger + guard |
| Auditor | S3\*, audit: checking what really happened | Code tests + a fresh Claude reviewer (Haiku) |
| Rework after a failed check | S4, adaptation (small form) | Code loop, at most 2 rounds |
| Coordination | S2 | Stage 2: file ownership (permission rules + guard), shared interface notes, a Sonnet decider for interface changes |
| Planner, scheduler, load meter | S3 (Stage 2) | One Sonnet planner call checked by code (DAG, disjoint ownership, coverage); a plain-code scheduler (3 workers); a load meter computed from the events |
| Task workers | S1 (Stage 2) | Fresh Sonnet calls with narrow packets, each in its own copy; only owned files are copied back |

> **Standing rule: from now on, a stage is not done until its features are visible in the UI.**
> See [`ui/ROADMAP.md`](ui/ROADMAP.md) for which views each stage adds.

## Quick start (Windows, local executor)

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/vsm ui                        # workbench UI on http://localhost:8787 (builds the frontend once)
.venv/Scripts/vsm run "build a CLI that ..."  # a fresh goal, run as one unit: charter -> work -> audit -> report
.venv/Scripts/vsm run --task demo-01        # or a demo task (adds its hidden acceptance tests; --plant-gap to demo rework)
.venv/Scripts/vsm answer <run> "..."        # answer a unit that stopped with needs_human
.venv/Scripts/vsm show last                 # replay (add --full, --diff, --raw; --follow for live)
.venv/Scripts/vsm list
.venv/Scripts/vsm reindex                   # rebuild var/index.sqlite from the JSONL logs
.venv/Scripts/vsm check-task                # validate the demo tasks
.venv/Scripts/python -m pytest --testmon 2>&1 | tee var/last_test.txt   # after an edit: only affected, fast tests
.venv/Scripts/python -m pytest -m "slow or not slow" 2>&1 | tee var/last_test.txt   # the full run, before every commit
.venv/Scripts/python -m pytest -m live      # real Claude runs (uses subscription quota; never in the full run)
```

Tests run in parallel (pytest-xdist, `-n auto`, at most 8 workers; `-n 0` for one process).
`slow` tests (over 5 s on their own) are skipped by default; `-m "slow or not slow"` is the full
suite and is required before every commit; CI (`.github/workflows/tests.yml`, windows-latest)
runs it on every push. pytest-testmon picks the tests an edit can affect (`--testmon`); its data
is in `.testmondata` (git-ignored). Test output goes to `var/last_test.txt`: read it instead of
running the suite again.

Frontend development: run `vsm ui --no-open` and then `npm run dev` in `ui/web` (Vite on :5173, proxying `/api`).
Frontend tests: `npm test` in `ui/web`.

Run data goes to `var/` (git-ignored, kept forever).
