# Sutra, from prompt to result: what really happens, and how much of VSM and VIPLAN is real

*Read on 2026-12-15 at `main` `efd6f5e`. This is a reading of the code, the tests and the event logs of the 44 real runs in `var/`. Nothing was changed and no new run was made.*

**Method.**
- Every claim carries a `path:line`, a test name or a real event.
- "**Fake engine only**" means only the tests have ever exercised it, through `tests/delegate_fakes.py` / `stage3_fakes.py` / `stage4_fakes.py`.
- All 44 runs in `var/runs` are live. Each has a real `claude` or `codex` CLI version in its `run_started` header, real model ids on its calls and raw engine logs; no log contains a fake engine. 38 are Claude runs and 6 are Stage 0 Codex smoke runs.
- Costs are the CLI's own estimates (`cost_is_estimate: true`), not bills.

---

## 1. In short

1. Sutra is a Python kernel that turns one prompt into a **unit**: a charter, then one of three ways of working (do it myself, hand out tasks, divide into child units), then a code audit, a fresh review and up to two rework rounds. All model calls go to `claude -p` behind a tight permission fence.
2. **The strongest part is the S1 → S3 → S3\* loop, and it has run live many times:**
   - a code-enforced budget ledger;
   - file ownership;
   - audits that catch false "done" claims and hollow tests.
3. **Recursion works as code. Live, it has only ever reached depth 1.**
   - Three live runs divided; none reached `done`.
   - At the default $2 budget, a child can never divide again (§2.14).
4. **S4 only looks inward.** It reacts to failed audits, and nothing observes an outside or a future.
5. **S5 only checks rules.** It keeps the work faithful to the user's words; it does no identity work and no S3/S4 balancing.
6. **Stage 5 has never fired in a real run.** That covers health signals, diagnosis, restructuring, rollback and mid-work divide: zero events in 44 runs, so these are fake engine only.
7. **Verdict.** The VSM is real as a **control and audit system** (S1, S3, S3\*, a static S2, policy-style S5) with a working recursive skeleton. It is mostly **named only** as a **viable system**: no outward S4, no homeostat, no real resource bargain and no algedonic bypass. The VIPLAN Mode II steps exist as data and code, but are shallow: TASCOI is filled with placeholders, two of the four complexity drivers are unused, and units are split by folder layout.

---

## 2. The journey of one prompt, step by step

**Who does each step:**
- **CODE** is the deterministic kernel.
- **LLM** is a `claude -p` call, named by its role and the model `engines.yaml` gives that role.

Each step below starts in plain language; the technical detail is in the fold.

| # | Step | Who | Main code |
|---|---|---|---|
| 1 | Intake (UI or CLI) | CODE | `ui/server/app.py:348-380`, `cli.py:32-74` |
| 2 | Run folder, ledger, log, sandbox | CODE | `kernel/unit_runner.py:552-620, 751-773` |
| 3 | Charter and identity (S5, TASCOI) | LLM `charter` (haiku), then CODE grounding | `unit_runner.py:338-389`, `kernel/charter.py` |
| 4 | The unit's choice | CODE evidence, then LLM `chooser` (haiku), then CODE hard-rule check | `kernel/choice.py:495-618`, `kernel/mode.py:244-389` |
| 5 | Budget carve and reservations (S3) | CODE | `kernel/ledger.py:60-133` |
| 6 | File ownership and guards (S2/S3) | CODE | `kernel/s2.py`, `kernel/guard.py` |
| 7 | Workers (`claude -p`) | LLM `worker`/`task_worker` (sonnet) inside a CODE fence | `adapters/claude_cli.py:125-301`, `sandbox/manager.py:209-239` |
| 8 | The three structures | mixed | `unit_runner.py:712-748`, `kernel/delegate.py`, `kernel/org.py` |
| 9 | Done checks, audit (S3\*), rework | CODE, then LLM `reviewer` (haiku) | `unit_runner.py:484-524`, `kernel/audit.py` |
| 10 | S4 signals, health, diagnosis | CODE triggers, then LLM `s4` / `diagnosis` (sonnet), then CODE S5 | `kernel/s4.py`, `kernel/health.py`, `kernel/diagnosis.py`, `kernel/s5.py` |
| 11 | Algedonic alarms | CODE routing | `kernel/alarms.py` |
| 12 | Restructuring mid-run (Stage 5) | CODE protocol around LLM proposals | `kernel/protocol.py`, `restructure.py`, `midwork.py`, `decide.py` |
| 13 | Questions to the human | CODE | `unit_runner.py:804-841, 623-660` |
| 14 | Child units and recursion | mostly CODE | `kernel/org.py:906-996`, `kernel/child.py:199-403` |
| 15 | Final report and deliverable | CODE | `unit_runner.py:832-902`, `kernel/report.py:40-70` |

### 2.1 Intake
The browser's New run page sends the goal and a budget, and the server answers at once with a run id while the run starts in a background thread. `vsm run "goal"` does the same from a terminal. Only one run may be active at a time.

<details><summary>Technical detail</summary>

- **Code paths.**
  - `POST /api/runs` → `start_run` (`ui/server/app.py:348-380`) → `run_unit_with_retries` (`kernel/unit_runner.py:947-954`).
  - The budget must be within $0.10–$20 (`unit_runner.py:549`).
  - A cross-origin POST is refused (`app.py:176-185`), and a second run returns 409 (`app.py:364-366`).
  - The CLI path is `cli.py:32-74`. A hidden `--mode` flag can force a tool (`cli.py:42-44`).
- **Retries.** Only `infra_error` is retried, at most twice, each time as a new run. `auth_error` and `usage_limited` are never retried (`unit_runner.py:950-953`).
  - The table `adapters/base.py:36 RETRYABLE` is **never read**.
- **Events.** None here yet.
- **What can go wrong.**
  - 400 for a bad body, 404 for an unknown task, 409 when busy.
  - **Bug:** after an `infra_error` retry, the run id the UI holds still points at the failed first attempt (`unit_runner.py:950-953`).

</details>

### 2.2 Run folder, ledger, log and sandbox
The kernel makes the run's folder, its event log and its budget ledger. A free-text goal gets default limits: $2, 80 turns, 2,700 s for the unit, and 900 s per call. The work folder is a temp folder with a fresh git repo; it is not a container.

<details><summary>Technical detail</summary>

- **Run setup.** `run_unit` (`unit_runner.py:552-620`).
  - The goal becomes a throwaway task (`kernel/tasks.py:69-81`, defaults at `tasks.py:13-29`).
  - The unit ledger gets budget_turns = 2×max_turns and budget_s = 3×timeout_s (`unit_runner.py:580-582`).
  - Logs go to `var/logs/<id>.events.jsonl` (`:575`), with raw engine streams per call in `var/logs/<id>/<call>.claude.jsonl` (`adapters/claude_cli.py:188-192`).
- **Sandbox.** `%TEMP%/vsm-runs/<id>/work` (`sandbox/manager.py:396-431`). Every process runs in a Windows Job Object capped at 4096 MB and 64 processes.
  - Docker and CPU limits are promised in a docstring but **not built** (`manager.py:7, 52`).
- **Events:** `run_started` (with a header of versions and permissions), `unit_started`, `sandbox_created`, `limits_set`.
- **What can go wrong:** any uncaught exception becomes `infra_error` (`:816-818`), which the wrapper retries.

</details>

### 2.3 Charter and identity (S5, TASCOI)
A cheap model turns the prompt into a charter: what to build, for whom, the done checks, the constraints and the decision rights. Code then keeps only the items that **quote the user's words almost exactly**. It removes invented scope, makes one repair call if needed, and pauses to ask the human if questions are open. Code also fills the TASCOI fields and adds the unit to the functions table.

<details><summary>Technical detail</summary>

- **Who:** LLM `charter` (haiku, 6 turns, Read/Glob/Grep; `engines.yaml:40-43`), once, or twice with the repair. Grounding is CODE.
- **Where.**
  - Flow: `unit_runner.py:338-389`.
  - Grounding: `kernel/charter.py:153-159, 209-228` (`MATCH_RATIO 0.85`; critical words such as negations and numbers must match), `254-282`, `235-251` (uncovered goal sentences).
  - TASCOI: `charter.py:165-191`.
  - Functions-table row: `kernel/functions.py:75-108`.
- **Events:** `charter_repair`, `uncovered_goal`, `invented_scope`, `charter_set`, `functions_table`, plus `call_started` / `call_finished` and the agent's own events.
- **What can go wrong.**
  - An invalid draft fails the unit.
  - Open questions, or zero grounded checks, lead to `needs_human`.
  - A TASCOI trace failure raises a ValueError, which is treated as `infra_error` and retried.
- **Honest notes.**
  - Code checks that the quote is in the goal, not that the item *means* the same thing as its quote. That is left to the reviewer (`charter.py:262-264`).
  - The charter's free-text decision rights change the functions table **by keyword matching** (`functions.py:41-54, 82-87`). For example, a "never … split" entry sets `creating_children=never`.
- **Test:** `tests/test_unit.py::test_invented_scope_is_removed`.

</details>

### 2.4 The unit's choice (one mode)
The unit picks its own way of working: do it myself, hand out tasks, divide into child units, ask for help, or raise an alarm. For a bigger job the kernel first gathers evidence: a draft task plan, an activity model, complexity drivers and a scored comparison. A cheap chooser model then decides, and code checks **only the hard limits**. After three refused choices, the kernel falls back to doing the work itself.

<details><summary>Technical detail</summary>

- **Evidence**, gathered only when the job is big enough (`choice.py:122-142`).
  - "Big enough" is the size rule (`mode.py:71-91`): medium/large, or at least 8 done checks *and* at least 3 named files.
  - Planner prefetch: LLM `planner` (sonnet), in a background thread (`delegate.py:79-96`).
  - LLM `activity_modeller` (sonnet), validated by code (`activities.py:141-166`).
  - Code drivers, plus LLM `driver_labeller` (haiku) (`drivers.py:163-186`).
  - The pure-code evaluator `mode.evaluate` (`mode.py:244-389`). Its **hard** rules: checkable outcome, own slice, strictly smaller, at most 4 children, depth left, units left, at least $0.50 per child after a 25% parent reserve. Its **advice** rules: coupling at most 0.34, the breaking point 14.
- **The choice.** LLM `chooser` (haiku, 4 turns, Read).
  - The prompt shows every candidate with its `[HARD]` and `[advice]` rules and a "RULE OF THUMB" line (`choice.py:201-278`).
  - Checks per tool: `check_hand_out` (a valid plan of width 2 or more, `:343-358`) and `check_divide` (`:384-430`).
  - At most `MAX_ATTEMPTS = 3`, then `work_myself` (`:56, 558-564`).
- **Events:** `plan_proposed`, `activities_proposed` / `activities_accepted`, `drivers_set`, `unit_choice` (S3), `unit_choice_checked` (S5), `unfold_decision`, `work_mode_chosen`.
- **Honest notes.**
  - Advice rules are not binding; the choice among allowed tools is LLM-judged.
  - For divide, **code picks the parts** from the evaluator's groupings; the agent can only name one or retitle parts (`choice.py:404-430`).
  - `kernel/decide.py` is *not* this choice. It is the approval policy for mid-run restructuring.
  - `delegate.decide()` (`delegate.py:117-131`) has no callers.
- **Live:** in real runs this one-mode `unit_choice` has fired once, in 4c54ba5d (work_myself). In that run the size rule called a 14-check app "small", so the chooser saw no evaluator.
- **Test:** `tests/test_choice.py::test_three_refusals_fall_back_to_work_myself_as_the_kernels_decision`.

</details>

### 2.5 Budget carve and reservations (S3)
Before every model call, the kernel **reserves** money and turns for it, and afterwards it settles the real cost. A call with nothing left to reserve is refused, so nothing can overspend by starting. A child's budget is a reservation held in its parent's ledger.

<details><summary>Technical detail</summary>

- **Where.**
  - `kernel/ledger.py:74-108` (reserve / settle / release).
  - `ledger.py:60-72` refuses a call when less than $0.01 or less than 20 s is left.
  - The call site is `unit_runner.py:201-233`. The reserved share becomes `--max-budget-usd` and `--max-turns`.
- **Shares.**
  - Tasks get `left/(remaining+1)`, with floors of $0.05 and 8 turns (`delegate.py:390-427`).
  - Children get `left×0.75/k` (`org.py:266-294`), held as `carve:<cid>#n` (`child.py:88-103`).
- **Events:** `guard_blocked` (budget / turns / time), `alarm_raised` (budget_exhausted), `budget_carved`, `budget_returned`, `over_carve`, `budget_moved`, `renegotiation`. Every `call_finished` carries its ledger entry.
- **What can go wrong.**
  - An engine overshoot is charged to the parent's reserve. If that reserve goes negative, the whole run is cancelled (`child.py:388-400`).
  - `usage_limited` closes a run-wide gate (`gate.py:14-30`).
- **Accounting doubt (derived from the logs, not proven).** A resumed session appears to be booked at its *cumulative* `total_cost_usd`. The ledger settles `result.cost_usd` as is (`unit_runner.py:288-291`). In 62fd9a8d the raw `modelUsage` of the two resumed calls matches whole-session totals, so that run may be over-counted by about $0.22 (21%).
- **Test:** `tests/test_child.py::test_a_child_can_not_spend_past_its_carve_out`.

</details>

### 2.6 File ownership and guards (S2 / S3)
Every file belongs to exactly one task or child, and each worker may only edit what it owns. After every call, code compares the files on disk with what the kernel expects and stops the unit if anything changed that shouldn't have.

<details><summary>Technical detail</summary>

- **Layers, all CODE.**
  1. The adapter's permission fence (§2.7).
  2. The project Guard, which snapshots before and after each call and scans write tools for outside paths (`guard.py:69-133`).
  3. Per-task `Edit(./owned)` rules (`s2.py:38-52`). After each call, the ownership diff is checked (`guard.py:90`; `delegate.py:507-514`), and changes are copied back only after the task's own check passes (`delegate.py:534-568`).
  4. A child's slice: its edits happen in a copy and are copied back under an `EscapeWatch` manifest (`unit_runner.py:128-159`; `child.py:340-360`).
  5. `EscapeWatch` on the run folder and logs (`guard.py:136-251`).
  6. Agent-config files (`CLAUDE.md`, `.claude/` …) are removed (`kernel/runner.py:36-40`).
- **Events:** `guard_blocked` (outside_write, escape, ownership, slice, scope, depth, budget …), `merge_done`, `merge_conflict`, `read_outside_packet`.
- **Known limit.** Bash is not fenced to the folder (`claude_cli.py:40-42`). The guard only sees the folders it watches (`guard.py:10`).
- **Live:** 42 permission denials and a `guard_blocked` (slice) in 650ff002.
- **Test:** `tests/test_failure_injection.py::test_two_units_editing_the_same_file_are_refused_by_s2_before_any_work`.

</details>

### 2.7 Workers: the `claude -p` call
Every model call goes through one door: `adapters/claude_cli.py`. It runs in a mode where anything not on an allow-list is refused without asking. It has a short list of tools, edits limited to its own folder, no network, no package installs, a cost cap and a turn cap. Its output is checked against a JSON schema.

<details><summary>Technical detail</summary>

- **Command** (`build_command`, `claude_cli.py:125-169`): `claude -p --output-format stream-json --setting-sources user --settings {disableAllHooks, block reads/writes outside working dirs} --strict-mcp-config --permission-mode dontAsk --tools … --allowedTools … --disallowedTools … --model --max-budget-usd --max-turns --append-system-prompt roles/<role>.md --json-schema … --resume|--session-id`.
  - The deny list `DENY` (`:30-39`): pip, curl, wget, git push/fetch/clone/config, npm, npx, WebFetch, WebSearch and `node -e`.
  - The repo and `var/` are denied too (`:85-97`).
- **Environment.** Built from scratch (`manager.py:118`). API keys are stripped (`adapters/base.py:21, 170-171`), so sign-in is the subscription in `~/.claude`.
- **Models** (`engines.yaml:13-142`):
  - worker, task_worker, planner, activity_modeller, decider, contract_writer, parent, s4, diagnosis: **sonnet**;
  - charter, chooser, reviewer, driver_labeller: **haiku**;
  - Codex is wired but no role uses it.
- **Outcomes** (`claude_cli.py:268-301`):
  - `timed_out`, `out_of_turns`, `over_budget`, `auth_error`, `usage_limited`, `bad_answer`, `infra_error`.
  - Timeouts, budget, usage, auth and infra errors **end the unit** (`unit_runner.py:58-60, 319-328`).
  - `out_of_turns` and `bad_answer` do not; the audit still decides.
  - There is no per-call retry.
- **Events:** `call_started`, the agent's events (`tool_call`, `permission_denied`, `final` …), `call_finished`, `worker_result` / `task_finished`.

</details>

### 2.8 The three structures
- **Work myself:** one sonnet worker does the job, then the audit runs, with up to 2 rework rounds in the same session.
- **Hand out:** a planner splits the job into up to 8 tasks. They run 3 at a time, each in its own copy, each checked before merging, with one rework each. Then the whole result is audited, with up to 2 fix rounds.
- **Divide:** child units are made and run in parallel. See §2.14.

<details><summary>Technical detail</summary>

- **Work myself:** `unit_runner.py:712-748` (rounds) and `407-433` (call). A worker may answer `need_help`, which pauses for a human, or `need_divide`, which starts a mid-work divide (§2.12).
- **Hand out:** `Delegation.run` (`delegate.py:975-1035`). Each task runs in its own copy (`:460-580`).
  - Interface changes go to LLM `decider` (`:826-883`).
  - A failed task triggers one replan (`:885-930`).
  - After the audit, fix tasks are routed (`split_fixes`, `:183`).
- **Events:** `task_started`, `task_finished`, `task_check`, `task_rework`, `merge_done`, `replan`, `integration_round`, `task_waiting`, `load_sample`, `task_promoted`.
- **Live:** hand out ran in 13 runs and reached `done` in 4. No task promotion has happened live.

</details>

### 2.9 Done checks, audit (S3\*) and rework
On a **clean copy** of the work, code runs the tests and checks that every done check has its own passing test named after it (`test_dc7_…`). It also checks that the tests really use the code: re-run with the code emptied, they must fail, and they must not just read the file as text. Changed modules must import. Only if all of that passes does a fresh reviewer model read the charter and the diff. One "high" finding fails the audit, and the findings go back to the same worker.

<details><summary>Technical detail</summary>

- **Code checks** (`audit.code_checks`, `audit.py:356-393`).
  - `safe_pytest`: jailed, own ini, `--noconftest`, no plugins (`manager.py:523-553`).
  - `safe_node_test` (`manager.py:579-609`).
  - Done checks with the hollow tests (`audit.py:95`) and text-only tests (`:182-302`) detection.
  - Imports and scope.
- **Review.** LLM `reviewer` (haiku, 12 turns) only if the code checks pass (`unit_runner.py:510-519`). A review that does not finish counts as a high finding.
- **Verdict:** `audit.py:422-425`.
- **Hidden acceptance tests**, demo tasks only.
  - They run *after* the unit with `isolated_pytest`: the agent's modules load in a separate process (`sandbox/isolate.py`).
  - They never change the unit's status (`unit_runner.py:864-872`).
- **Events:** `check_result`, `review_findings`, `audit_verdict`, `rework_sent`, `tests_checked`, `report_mismatch`.
- **What can go wrong.**
  - After the maximum rework rounds the unit fails ("audit still failing", `:738-742`).
  - During the audit, the agent's code still runs inside pytest's own process (`manager.py:534`).
- **Live:** 57 `audit_verdict`s and 42 `review_findings`. False "done" claims were caught live (`report_mismatch` in 4c54ba5d, 91edaebd, cbe8c7d6).
- **Tests:** `test_unit.py::test_false_done_claim_is_always_caught`, `test_unit.py::test_done_check_tests_that_dont_touch_the_deliverable_fail`.

</details>

### 2.10 S4 signals, health and diagnosis
S4 is asked for advice in four cases:
- the human adds a requirement;
- the audit fails a second time;
- a child's interface change is rejected;
- a dependency is missing.

Its proposal is then accepted or refused by S5 **code rules**. Separately, health signals are computed from events, and a diagnosis model suggests a local fix first and a restructure only if the problem persists. These signals only run inside units that hand out or divide.

<details><summary>Technical detail</summary>

- **S4.**
  - Triggers: `s4.py:100-136`.
  - The call is LLM `s4` (sonnet, 4 turns), at most 2 per unit (`s4.py:183-221`).
  - S5 arbitration is code (`s5.py:45-92`). A goal change or a loosened constraint goes to the human; out-of-scope paths are refused; over-budget requests are refused.
- **Health.** Six signals (`health.py:140-217`): escalation_rising, budget_ahead_of_progress, repeated_audit_failures, heavy_messaging, few_decisions, report_mismatch.
  - Thresholds: `engines.yaml:147-157`.
  - Diagnosis is LLM `diagnosis` (sonnet) (`diagnosis.py:171-250`). A structural answer is withheld until a local fix has failed (`:200-236`).
- **Reachability.** `diagnosis.poll` is called **only** from the delegate queue (`delegate.py:707, 994`) and the divide loop (`org.py:339, 958`). **A unit that works alone is never monitored.**
- **Root bug, seen live.** At the root `ctx.owns` is None (`unit_runner.py:107`). `s5.py:84-87` therefore refuses **every** proposal that names paths. In 4c54ba5d, the only root S4 proposal ever made was refused for this reason.
- **Events:** `requirement_received`, `s4_triggered`, `s4_proposal`, `s5_decision`, `health_signal`, `diagnosis`.
- **Live:** `s4_triggered` 4, `s4_proposal` 2. `health_signal` and `diagnosis` **0**.

</details>

### 2.11 Algedonic alarms
Units, workers and the chooser can raise one of four alarms: blocked, unsafe action, goal looks wrong, budget exhausted. Code routes each one to the lowest unit that has the right to handle it, normally the parent. Only "goal looks wrong" at the root goes straight to the human.

<details><summary>Technical detail</summary>

- **Code.**
  - `alarms.py:19, 55-108`. Rate limit: 3 per unit; safety and goal alarms are never suppressed (`:20-21`).
  - Drained at loop points (`:119-140`). An unfolding parent can refuse, hold or move budget (`org.py:363-379`).
- **Events:** `alarm_raised`, `alarm_routed`, `alarm_resolved`.
- **Live:** 5 alarms, all raised by code. Four were routed back to the unit that raised them and "resolved" with a label ("retry rules apply", `s4.py:163`). **None reached a human.**
- **Test:** `tests/test_alarms.py::test_alarm_reaches_lowest_authority`.

</details>

### 2.12 Restructuring mid-run (Stage 5)
There are four ways a structure can change while a run is going:
- a worker asks to divide mid-work;
- a task asks to become a child unit;
- a diagnosis proposes a split or merge;
- S4 proposes a rescope.

The kernel checks the authority and the anti-oscillation limits, pauses the affected units at a safe point, applies the change, watches health, and rolls back if health gets worse.

<details><summary>Technical detail</summary>

- **Entry points.**
  - `midwork.divide_unit` (`midwork.py:106-155`, at most 1 per unit).
  - `midwork.promote_task` (`:202+`).
  - Structural diagnosis (`diagnosis.py:160-168`).
  - `org.apply_s4` (`org.py:667`).
- **The protocol.** `protocol._submit` (`protocol.py:1391-1449`): oscillation limits (3 changes, $0.50, 120 s cooldown; `oscillation.py:71-94`) → `decide.py:145-195` authority → pause (`checkpoint.py:159-189`) → transfer and apply → `observe`, with rollback if the health score gets worse (`protocol.py:1464-1505`).
- **Events:** `restructure_proposed`, `restructure_checked`, `restructure_applied`, `restructure_rolled_back`, `unit_paused`, `unit_resumed`, `orggraph_version`, `task_promoted`.
- **Live:** **none of these has ever fired.** This is fake engine only.
- **Tests:** `test_stage5_scenarios.py::test_4_a_split_that_makes_health_worse_is_rolled_back_and_the_run_finishes`, `test_mid_work_divide.py::test_a_task_divides_mid_work_and_becomes_a_child_unit`.
  - The scenarios *inject* the signals that trigger them (`tests/test_stage5_scenarios.py:131-150`).

</details>

### 2.13 Questions to the human
If the charter has open questions, a worker says it needs help, or an alarm reaches the human, the run pauses as `needs_human` and saves its state. An answer (in the UI or with `vsm answer`) resumes it from where it stopped. A child unit or a task cannot ask the human mid-run. Its question becomes a failure instead.

<details><summary>Technical detail</summary>

- **Code.**
  - Pausing: `unit_runner.py:804-812, 835-841, 926-944`.
  - Resuming: `answer_unit` (`:623-660`), which rebuilds the ledger and adds the answer as a clarification.
  - A child cannot ask: `child.py:322-327`. A task's `need_help` is not forwarded: `delegate.py:536-537`.
- **Events:** `needs_human`, `run_resumed`, `human_answer`.
- **Live:** 5 runs paused and 2 were answered.
  - In 830da318 the root's fix worker asked a real question ("Should importers.bank.dedupe enforce the money-input rules?"). It went nowhere, and no `needs_human` was logged.

</details>

### 2.14 Child units and recursion
When a unit divides:
1. Code builds each child's charter from one of the evaluator's groupings; a model only writes the title and customer.
2. Each child gets an equal budget slice, its own folder slice and its own sandbox.
3. Each child runs **the same pipeline** as the root, so it can itself work alone, hand out or divide.
4. Finished children are merged under a lock.
5. The parent re-runs each child's done checks on the merged result, then audits the whole result.
6. A failed child is retried once, narrowed to what failed. The parent absorbs it if it is tiny; otherwise it fails.

<details><summary>Technical detail</summary>

- **Code.** `org.Unfolding.run` (`org.py:906-996`).
  - Contracts: `org.py:182-202`, plus LLM `parent` (registry) and `contract_writer`, both sonnet.
  - Carve: `org.py:266-294`.
  - `run_child` (`child.py:199-403`): `s5.check_charter` checks the child's charter against the **original goal** (`s5.py:95-109`). `tree.admit` caps depth 3, 12 units and 8 live (`tree.py:90-100`).
  - The merge: `org.py:421-537`. The failure rule: `org.py:450-471`. Spot checks: `org.py:731-779`.
- **A practical limit, from code arithmetic.** A unit can divide in two only with at least **$1.34 left** (`choice.py:159-162`: left×0.75/2 ≥ $0.50).
  - With the default $2 run, a depth-1 child gets at most about $0.75, so **a second level is always refused**.
  - Nesting needs roughly $3.60 or more at the root.
- **Events.**
  - Parent: `budget_carved`, `unit_created`, `s5_decision`, `child_report`, `child_decision`, `merge_done`, `spot_check`, `commitment_sample`, `renegotiation`, `budget_returned`, `integration_round`.
  - Children write the full unit stream into the same file.
- **Live:** 3 runs made children, all at depth 1.
  - 650ff002 divided on its own (auto). 830da318 and 7ae1c320 were forced with `--mode unfold`.
  - None reached `done`, and `renegotiation` has never fired.
- **Test:** `tests/test_recursion.py::test_a_child_that_finds_a_decoupled_slice_unfolds_a_second_level` (fake engine).

</details>

### 2.15 Final report and deliverable
The work is frozen into `var/runs/<id>/final/` with a diff. `report.json` is built **from data**: the status comes from the checks, never from the worker's claim. The only model-written text in it is the worker's own summary, which is empty when the root handed out or divided. The UI then serves the files, the diff, the tests and a sandboxed preview.

<details><summary>Technical detail</summary>

- **Code.**
  - Freeze: `unit_runner.py:832-902`; `manager.py:455-462`.
  - Report: `report.py:40-70`.
  - Endpoints: `/deliverable`, `.zip`, `/report`, `/diff`, `/tests` (`app.py:152-168, 288-292, 402-429`).
- **Events:** `freeze_done`, `report_mismatch` (summary / acceptance), `unit_report`, `unit_finished`, `tests_checked`, `run_finished`, `sandbox_deleted`, `run_closed`.

</details>

### Sequence: one prompt, end to end

```mermaid
sequenceDiagram
    autonumber
    actor H as Human
    participant UI as UI server / CLI
    participant R as unit_runner (code)
    participant L as Ledger + Guard (code)
    participant CH as charter (haiku)
    participant CO as choice.py + chooser (haiku)
    participant EV as planner / activity_modeller (sonnet), driver_labeller (haiku)
    participant W as workers (sonnet) / children
    participant AU as audit (code) + reviewer (haiku)
    participant S4 as s4 (sonnet) + s5 (code)
    participant LOG as events.jsonl
    H->>UI: POST /api/runs {goal, budget}
    UI->>R: run_unit_with_retries (thread), 202 {run_id}
    R->>LOG: run_started, unit_started, sandbox_created
    R->>L: reserve
    R->>CH: claude -p (CharterDraft schema)
    CH-->>R: draft
    R->>R: ground every item in the goal's words (code)
    R->>LOG: charter_set, functions_table
    alt open questions
        R->>LOG: needs_human (pause)
        H->>UI: answer, run resumes
    end
    R->>CO: choose()
    opt job big enough
        CO->>EV: plan prefetch, activity model, driver labels
        EV-->>CO: evaluator scores (code)
    end
    CO->>CO: chooser picks a tool, code checks hard limits (3 tries, then work_myself)
    CO->>LOG: unit_choice, unit_choice_checked, work_mode_chosen
    alt work_myself
        R->>W: one worker call (fenced claude -p)
    else hand_out
        R->>W: tasks in parallel, task checks, copy-back
    else divide
        R->>W: child units (same pipeline, recursive)
    end
    loop audit rounds (max 2 rework)
        R->>AU: tests, done checks, hollow and text-only checks, imports, on a clean copy
        AU->>AU: reviewer only if code checks pass
        AU-->>R: audit_verdict
        R->>S4: on the 2nd failure, S4 proposal, S5 rules
        R->>W: rework_sent (same session)
    end
    R->>LOG: freeze_done, unit_report, run_finished, run_closed
    UI-->>H: deliverable, report, diff
```

### Sequence: recursion (a unit divides, a child divides again)

```mermaid
sequenceDiagram
    autonumber
    participant P as Root (depth 0)
    participant T as RunTree (depth 3, 12 units, 8 live)
    participant S5 as s5.check_charter + functions table
    participant C1 as Child c1 (depth 1)
    participant G as Grandchild c1.a (depth 2)
    P->>P: chooser picks divide, code checks the grouping's hard rules
    P->>P: registry (parent, sonnet) + child charters (code + contract_writer)
    P->>P: carve each child left x 0.75 / k (min $0.50)
    P->>S5: child sources must trace to the ORIGINAL goal
    P->>T: admit c1
    P->>C1: run_child, sandbox seeded from the parent's work
    C1->>C1: own chooser (no charter call)
    Note over C1: divide again only if left x 0.75 / 2 >= $0.50, so never at the $2 default
    C1->>T: admit c1.a
    C1->>G: run_child
    G->>G: work_myself, audit, report
    G-->>C1: owned changes, merged under lock
    C1->>C1: spot check, integration audit
    C1-->>P: ChildResult
    P->>P: merge, re-run each child's done checks, integration audit (2 fix rounds)
    alt child failed
        P->>P: retry narrowed once, absorb if 1 check or fewer, else fail
    end
```

---

## 3. Two real runs, traced

### 3.1 Run 830da318: the run that divided, and still failed

**Setup**
- **Task:** `demo-11`, "Build three independent Python packages for personal money tracking" (`ledger/`, `importers/`, `reports/`).
- **Started:** 2026-12-14 19:27 UTC.
- **Budget:** $12 / 1,200 turns / 10,800 s.
- **Mode:** divide was **forced** (`--mode unfold`).
- **Models:** 21 haiku calls and 8 sonnet calls.

**Result**
- **Status:** `failed`, "the integration audit still fails after 2 fix round(s)".
- **Hidden acceptance tests:** **24/24 passed**.
- **Spent:** $0.7399 of $12 (6.2%), 182 of 1,200 turns, 1,044.7 s.

**Shape:** the root, with three children at depth 1. Nothing divided further.

| Unit | Owns | Done checks | Chose | Spent |
|---|---|---|---|---|
| root | nothing | dc34, dc57–dc60 (kept as "cross-cutting") | divide 3 by area | $0.3154 |
| c1 | `ledger/` | dc1–dc26 | hand out 5 tasks | $0.1902 |
| c2 | `importers/` | 26 checks | hand out 3 tasks | $0.2152 |
| c3 | `reports/` | dc54–dc56 | work alone | $0.0191 |

**Why it divided:** the decision reads "unfold 3 (by area) wins with net +2.13; execute: net -7.00; delegate: net +0.70".
- Coupling between children was 0/12.
- A single delegating parent was projected at 18 decisions, above the breaking point of 14.
- The same decision also said: "parent keeps the cross-cutting part … dc34, dc57–dc60".

**What happened.**

| t (s) | Unit | Event |
|---|---|---|
| 0–81 | root | charter (2 haiku calls). One ungrounded item was repaired and one invented item removed, leaving **60 done checks** |
| 81–99 | root | activity model (10 activities), drivers, then **divide 3 by area** |
| 100–112 | root | registry (0 interfaces), contracts, 3× S5 accept, 3× carve of $2.9613 / 297 turns |
| 111–196 | c3 | works alone; audit PASS at +196 s |
| 149–401 | c1 | 5 tasks, all passing their checks first time; review (4 findings, 0 high); PASS at +401 s |
| 142–596 | c2 | 3 tasks; review **FAIL (2 high**, receipt parsing); fix T3; second review PASS at +595 s |
| 621–640 | root | spot checks of c1, c2 and c3 all pass |
| 662 | root | audit: **207/207 tests**, but done checks FAIL with "no test for dc34, dc57, dc58, dc59, dc60" |
| 663–868 | root | fix worker writes tests in `tests/parent/`, finds a real bug in c2's `importers.bank.dedupe`, can't edit it, and asks a question that never reaches a human |
| 901 | root | audit FAIL (389/397), `blocked` alarm, **S4 call ends `error_max_turns` after 2 turns ($0.1171), no proposal** |
| 911–1004 | root | fix 2: "I made no changes" |
| 1042 | root | audit FAIL, unit failed; **hidden tests 24/24 pass** at +1044 s |

**Root cause:**
1. The parent kept five cross-cutting checks but owns no code.
2. The gate only counts tests named `test_dcN`, and the parent's tests had other names.
3. Those tests found a real bug in a finished sibling, which the parent was not allowed to fix.
4. The question never reached the human.
5. S4 ran out of turns.

Later fixes are in the git history: 59abe13 routes a held test that fails on a child's code back to that child, and 8f7385e gives S4 4 turns.

**Where money and time went.**
- The 8 sonnet "thinking" calls cost **$0.4950 (67%)**. The one failed S4 call ($0.1171) cost more than all nine haiku task workers together ($0.1114).
- The root sat idle for about **484 s** while its children worked.
- c2 was the critical path, and its two reviews took 191 s of its 484 s.
- For 180.9 s only kernel code ran (tests, merges, spot checks).
- Tokens: 258,508 output, 2,096,025 cache read, 598,214 cache write.

```mermaid
gantt
    title 830da318, divided (seconds from start)
    dateFormat X
    axisFormat %s
    section root
    charter x2 haiku :0, 76
    activities drivers registry contract :81, 106
    idle while children work :crit, 112, 596
    spot checks and audit :596, 662
    parent fix 1 :663, 868
    S4 out of turns :crit, 902, 911
    parent fix 2 :911, 1004
    section c1 ledger
    model and plan :111, 148
    5 tasks :150, 348
    review PASS :358, 401
    section c2 importers
    model and plan :112, 142
    3 tasks :143, 311
    review FAIL 2 high :crit, 345, 432
    fix T3 :432, 467
    review PASS :492, 595
    section c3 reports
    work and review :112, 196
```

### 3.2 Run 62fd9a8d: the calendar clone that failed

**Setup**
- **Goal (free text):** "create me a google calendar clone", with views, navigation, event CRUD, persistence and auth; "a website is required".
- **Started:** 2026-12-15 09:55 UTC.
- **Budget:** $2 / 80 turns / 2,700 s.
- **Mode:** divide was asked for.
- **Models:** 9 sonnet calls and 3 haiku calls.

**Result**
- **Status:** `over_budget`.
- **Spent:** $1.0522 recorded (52.6%) and 60 of 80 turns, in 357 s.

**What happened.**

| t (s) | Event |
|---|---|
| 1–17 | charter (haiku): 11 done checks; `never`: "use the network or install packages" |
| 17–35 | activity model rejected once (a source not in the goal's words), then accepted: 4 activities |
| 41 | **divide refused** ("no unfold candidate passes its rules"); hand out chosen instead |
| 42–71 | plan (sonnet, 29.6 s): 5 tasks, width 3, **Flask + SQLite** |
| 73–103 | T1 (db), T2 (views), T4 (page shell) in parallel; all pass |
| 120–179 | T3 (server) **fails: `No module named 'flask'`**, with installs banned |
| 183–222 | T3 rework ships a hand-written Flask stand-in (12/12 tests) |
| 232–290 | T5 (client JS), 14 turns: "never calls /api/view … which the interface lists" |
| 297–312 | kernel checks all **pass**: 32/32 tests, done checks, imports, scope |
| 312–356 | reviewer (haiku): **13 findings, 7 high**: "the tests call endpoints app.js never uses; the client tests are substring checks" |
| 357 | fix round for T3 + T5, then "T3 waits: not enough budget left for a share"; `budget_exhausted`, then **over_budget** |

**Root cause.**
- **It ran out of *turns*, not money.** 20 turns were left, and 20 ÷ (2 fix tasks + 1) = 6, below the 8-turn minimum per task. Money would have allowed about $0.32 per task. This is reconstructed from the ledger and the code at a6e50e8; commit 79809a4 states the same arithmetic.
- **The kernel's gates were fooled by tests that never touched the UI.** Only the haiku reviewer caught it. The text-only-test detector was added after this run.

**Money note (derived).** The two resumed calls look booked at whole-session cost, so the real spend may be about $0.83 rather than $1.05.

```mermaid
gantt
    title 62fd9a8d calendar clone (seconds from start)
    dateFormat X
    axisFormat %s
    section setup
    charter haiku :1, 17
    activities rejected then ok :17, 35
    drivers :35, 41
    plan sonnet :42, 71
    section lane W1
    T1 db :73, 103
    T3 server FAIL no flask :crit, 120, 179
    T3 rework :183, 222
    T5 client js :232, 290
    section lane W2
    T2 views :73, 100
    section lane W3
    T4 shell :73, 95
    section audit
    kernel checks pass :297, 312
    review 7 high :crit, 312, 356
```

### 3.3 How often each feature fired in all 44 real runs

Recorded spend across all runs is **$10.86**.

Final statuses:

| Status | Runs |
|---|---|
| done | 16 |
| ok (Stage 0) | 12 |
| failed | 8 |
| needs_human | 3 |
| over_budget | 2 |
| guard_blocked | 2 |
| no `run_finished` | 1 |

| Feature (event) | Runs where it fired |
|---|---|
| Audit (`audit_verdict`) | 26 |
| Hand out tasks (`task_started`) | 13 (4 reached `done`) |
| Fix rounds (`integration_round`) | 9 |
| Single-worker rework (`rework_sent`) | 7 |
| Alarms (`alarm_raised`) | 5 (none reached a human) |
| Question to a human (`needs_human`) | 5 (2 answered) |
| S4 triggered (`s4_triggered`) | 4 (2 proposals) |
| Divide into child units (`unit_created`) | **3**, all depth 1, none `done`; 2 of the 3 were forced |
| Divide asked for but refused | 3 of 5 that asked |
| One-mode choice (`unit_choice`) | **1** (work_myself) |
| Spot check of a child | 1 |
| Renegotiation | **0** |
| Health signal, diagnosis, restructure, mid-work divide, task promotion | **0** |
| Requirement change from the human | **0** |

---

## 4. VSM scorecard

**Status:**
- **Code** = working as code.
- **LLM** = working via LLM.
- **Partial** = some of it works.
- **Named** = only the name exists.
- **Missing** = not there at all.

**"Live"** = fired in a real run.

| Element | Status | Evidence (code · test) | Live? | Honest comment |
|---|---|---|---|---|
| **S1 operations** | **LLM** (work), **Code** (boundaries) | `unit_runner.py:407`, `s2.py:45`, `guard.py:121,139` · `test_unit.py::test_happy_path_charter_work_audit_report` | Every run | Real. The model does the work and code enforces where it may write. |
| **S2 coordination** | **Partial** | One owner per file `plan.py:189-206`; interface registry `contracts.py:206-231`; decider `delegate.py:843-847` · `test_failure_injection.py::test_two_units_editing_the_same_file_are_refused_by_s2_before_any_work` | Static split yes; dynamic once (650ff002, rejected) | Anti-conflict by partitioning up front. There is no continuous damping between running S1s, and workers never see each other. `oscillation.py` sounds like S2, but it damps *restructuring* flip-flops. |
| **S3 control** | **Code** | `ledger.py:60-108`, `org.py:558-610` · `test_child.py::test_a_child_can_not_spend_past_its_carve_out` | Yes (11 carves, 121 commitment samples) | The most trustworthy code in the repo. One doubt: resumed calls may be over-counted (§2.5). |
| **S3 resource bargain** | **Partial** | equal split `org.py:274-278`; one renegotiation per child `org.py:585-646` · `test_unfold.py::test_drift_triggers_one_renegotiation_and_budget_moves_stay_consistent` | Renegotiation never | A formula, not a bargain. No child states what it needs or commits to an output. |
| **S3\* audit** | **Code + LLM** | `audit.py:95, 182-302, 305-340`; spot checks `org.py:731-779` · `test_unit.py::test_false_done_claim_is_always_caught` | Yes (57 verdicts, 3 spot checks) | Strong and honest. But it runs at the end of every round, not sporadically, and the "independent" reviewer is the same model family (haiku). |
| **S4 intelligence (outside and future)** | **Partial** (inward), **Missing** (outward) | Triggers `s4.py:100-136`; no code emits `s4_scan` (it exists only in `ui/web/src/lib/stag.ts:68`); the VSM tab prints "not monitored yet" (`Diagram.tsx:137`) · `test_s4_s5.py::test_each_trigger_calls_s4_once` | 4 triggers, 2 proposals | Functionally an S3 rework adviser labelled S4. It has no model of the environment and no anticipation. |
| **S5 policy and identity** | **Partial** | `s5.py:45-109`; charter grounding `charter.py:153, 254` · `test_s4_s5.py::test_s5_proposal_rules` | Yes (9 `s5_decision`) | A solid policy-compliance gate, but with no identity work. **Root bug:** every path-bearing proposal is refused (`s5.py:84-87`, seen in 4c54ba5d). |
| **S3–S4 homeostat** | **Named / Partial** | Stage 4: S4 → S5 (`s4.py:211-212`); Stage 5: `decide.py:145-178` · `test_restructure_policy.py::test_an_out_of_rights_change_goes_to_the_nearest_owner` | Stage 4 path twice; Stage 5 path never | A one-way approval chain, not a two-way balance. S3 never asks S4 anything. |
| **Algedonic channel** | **Partial** | `alarms.py:19, 55-108` · `test_alarms.py::test_alarm_reaches_lowest_authority` | 5 alarms, none reached a human | Ordinary escalation up the hierarchy, with rate limits that *keep* signals from the root. There is no bypass and no escalation on a timeout. |
| **Environment** | **Named** | environment = top folder (`drivers.py:53-68`); requirement inbox `s4.py:57` · `test_drivers.py::test_environment_is_the_top_folder_and_services_tests_do_not_count` | Never | "Environment" is a renamed file slice. Nothing outside the system is measured. |
| **Channels between systems** | **Partial** | `orggraph.py:112-128` records channels; the traffic flows through charters, `report.py:13`, the registry and alarms · `test_restructure_api.py::test_the_version_chain_is_consistent_and_each_version_carries_its_diff` | Command and report yes | The command/report axis is real. The resource-bargain, S3–S4, S2-between-S1s and environment channels are absent; the channel list is metadata only. |
| **Recursion (each unit a viable system)** | **Partial** | `child.py:199`, `unit_runner.py:673`, `tree.py:90` · `test_recursion.py::test_a_child_that_finds_a_decoupled_slice_unfolds_a_second_level` | Depth 1 only | Recursive *control*, not yet recursive *viability*. A child's identity is imposed, and its S4/S5 are its parent's checks. Nesting is blocked by money at the $2 default. |
| **S1 autonomy / discretion** | **Partial** | `choice.py:495-566`, `roles/chooser.md`; parts are picked by code (`choice.py:404-430`) · `test_choice.py::test_soft_rules_never_bind_the_agent` | 1 choice | The right design: the agent chooses and the kernel guards. But only one live choice has been made, and when dividing the agent picks from a code-made menu. |
| **Variety balance (Ashby)** | **Partial** | attenuators: grounding, `report.py:13-26` compact reports; load proxy `mode.py:258-260` (breaking point 14 / 30k tokens), `loadmeter.py:129` · `test_evaluator.py::test_a_large_loosely_coupled_job_unfolds` | Proxies logged; 2 refusals on the breaking point | A single-number proxy for management load, calibrated on two 3-task runs. Environmental variety is never estimated. |

**VSM names used as labels only.**
- `rework_sent` and `integration_round` are tagged S4 (`log/events.py:64, 68`); they are S3 work.
- The "S4 activity modeller / driver labeller" (`engines.yaml:103, 110`) does VIPLAN design work, not S4 intelligence.
- The contract writer is "S5" in `engines.yaml:117` but "S2" in `log/events.py:89`.
- `vsm/` and `viplan/` still say "Empty in Stage 0".
- `docs/architecture.md`, which the UI shows, still describes Stage 1.

---

## 5. VIPLAN Mode II scorecard

| Step | Status | Evidence (code · test) | Live? | Honest comment |
|---|---|---|---|---|
| **Goal and identity (TASCOI)** | **Partial** | `charter.py:70-107, 165-191` · `test_functions.py::test_tascoi_fields_trace_to_the_goal_and_real_assignments` | Every charter | T and C come from the model and are strongly grounded. A, S, O and I are filled mechanically: actors = `<unit>:worker`, suppliers = goal quotes, interveners = "local sandbox" plus constraints. In 4c54ba5d the *features* are listed as suppliers. No kernel code reads TASCOI back, and there is no identity statement. |
| **Primary activities** | **LLM + code validation** | `activities.py:27-43, 63-100, 141` · `test_activities.py::test_bad_activity_graphs_are_caught` | 14 accepted | Real and well validated. It only exists when a unit is evaluated (≥ 8 done checks or "big"), so small jobs have no activity model. |
| **Complexity drivers** (technology, geography/environment, customer, time) | **Partial** | code: area/coupling `drivers.py:53-133`; labels `drivers.py:163-187`; grouping uses only area, technology and decision_load (`mode.py:171-181, 322-331`) · `test_drivers.py::test_labels_come_from_the_model_only_when_in_the_list` | 14 `drivers_set` | **Customer and time are labelled and logged but never used.** In practice the drivers collapse to "folder + technology label". |
| **Unfolding complexity into recursion levels** | **Partial** | `mode.py:159-228` (clustering), `mode.py:244-389` (evaluator) · `test_evaluator.py::test_a_large_tightly_coupled_job_does_not_unfold` | 20 decisions; 1 auto unfold (failed); never depth 2 | Greedy, one level at a time, decided locally. There is no whole-run unfolding artefact. Several refusals were right (coupling, breaking point). |
| **Recursion / functions table** | **Partial (mostly named)** | `functions.py:26-141` (7 functions × decide/propose/never, keyword-mapped) · `test_functions.py::test_a_child_acting_outside_its_row_is_blocked` | 12 tables | A rights matrix per unit, which is useful but a different artefact from Espejo's activities × levels × functions table. Activities don't appear in it, and keyword mapping is fragile (most of 830da318's `may_decide` lines are "unmapped"). |
| **Discretion and resource bargain** | **Partial** | rights `charter.py:61-68` → functions table; slices `s2.py:45`, `guard.py:139`; equal split `org.py:274-278` · `test_unfold.py::test_a_move_from_a_sibling_keeps_the_total` | Carves yes; bargain never | Discretion is clearly bounded by code. There is no bargain: children are never asked what they need. |
| **S2–S5 functions per level** | **Partial** | per unit: ledger, guard, audit, S4 hooks, functions-table row; S5 for a child = the parent's `check_charter` (`s5.py:95`) · `test_failure_injection.py::test_a_missing_dependency_escalates_once_to_s4_and_s5_rules_on_it` | Depth 1 (830da318, 7ae1c320) | The structure really is replicated at every level, and the weak functions (S4 outward, S5 identity) are equally weak at every level. |
| **Monitoring and redesign** | **Code, fake engine only** | `health.py:140`, `diagnosis.py:171`, `protocol.py:1332-1505`, `restructure.py:68,190`, `oscillation.py:71` · `test_stage5_scenarios.py::test_4_a_split_that_makes_health_worse_is_rolled_back_and_the_run_finishes` | **Never** | The most VIPLAN-faithful idea in the repo (structure as a hypothesis that is monitored and revised), but unproven live. It also never runs for a unit that works alone. |

### Are the activity breakdown and the organisation breakdown kept apart?

**As data, yes.**
- **Activities** (what must be done): `kernel/activities.py:24-43`, stored in `activities.json`.
- **Tasks** (how a manager hands work out): `kernel/plan.py:56-78, 320`, stored in `taskgraph.json`.
- **Organisation** (who is a unit): `kernel/orggraph.py:34-38`, stored in `orggraph.json`. Its docstring says it stays separate from the task graph.
- Units are *derived* from activities by code clustering (`mode.py:159-228`), and each unit records its activity ids (`org.py:194`).

**In substance, less than it looks.**
- **The planner never reads the activity graph.** It runs *in parallel* with the activity modeller as a prefetch (`delegate.py:76-87`), so two model calls break the same job down independently and nothing reconciles them.
- **The org breakdown is effectively the folder layout**, because clustering is by area = top folder.
- **There is no persistent multi-level activity tree.** Each child re-models its slice from scratch.

---

## 6. The current architecture

```mermaid
flowchart TB
  subgraph Browser["Browser: ui/web (React 18, Vite)"]
    pages["App.tsx + router<br/>overview, runs, run tabs, new, tasks, architecture"]
    userun["run/useRun.ts<br/>EventSource + refetch"]
  end
  subgraph Server["ui/server/app.py (FastAPI, 127.0.0.1:8787)"]
    api["REST: runs, answer, cancel,<br/>requirements, deliverable"]
    sse["SSE stream<br/>tails events.jsonl every 0.3 s"]
    thread["daemon thread<br/>one run at a time"]
  end
  cli["cli.py<br/>vsm run / answer / show / ui"]
  subgraph Kernel["kernel/ (37 modules, about 11.8k lines)"]
    ur["unit_runner.py<br/>charter, choice, work, audit, report"]
    choice["choice.py + mode.py<br/>chooser + hard limits"]
    del["delegate.py, plan.py, scheduler.py, s2.py"]
    org["org.py, child.py, contracts.py<br/>orggraph.py, tree.py, functions.py"]
    reg["health, diagnosis, s4, s5<br/>protocol, checkpoint, restructure"]
    s3["ledger, guard, gate, alarms, audit"]
  end
  subgraph Doors["The doors"]
    cad["adapters/claude_cli.py<br/>only builder of claude argv"]
    xad["adapters/codex_cli.py"]
    sbx["sandbox/manager.py<br/>only process starter, Job Objects"]
    iso["sandbox/isolate.py<br/>hidden-test proxy"]
  end
  claude["claude -p<br/>dontAsk, stream-json"]
  subgraph Var["var/ (git-ignored)"]
    ev["logs/id.events.jsonl"]
    raw["logs/id/call.claude.jsonl"]
    runs["runs/id: final, diff, report,<br/>orggraph, functions, taskgraph, children"]
    db["index.sqlite"]
  end
  cfg["engines.yaml, roles/*.md, tasks/"]
  pages -- "POST /api/runs" --> api
  userun -- "GET run" --> api
  userun -- "stream" --> sse
  api --> thread --> ur
  cli --> ur
  ur --> choice
  choice --> del
  choice --> org
  org -- "children recurse" --> ur
  ur --> reg
  ur --> s3
  ur --> cad
  del --> cad
  org --> cad
  cad -- "Executor.start" --> sbx
  sbx --> claude
  sbx -- "check()" --> iso
  claude -- "stdout" --> cad
  cad --> raw
  cad -- "agent events" --> ev
  ur -- "our events" --> ev
  ur --> runs
  ur --> db
  ev --> sse
  api --> db
  cfg --> ur
  subgraph QA["tests + CI"]
    pyt["pytest: 494 collected<br/>fake engines replay"]
    vt["vitest: 29 files"]
    ci["GitHub Actions, windows-latest"]
  end
  ci --> pyt
  ci --> vt
  pyt -. "fakes replace" .-> cad
```

### The parts, in one sentence each

**Entry points**
- **`cli.py` / `ui/server/app.py`.** The two front doors, and both call the same `run_unit_with_retries`. The server binds to 127.0.0.1, refuses cross-origin writes, runs one run at a time and streams the event log over SSE.

**The run itself**
- **`kernel/unit_runner.py` (954 lines).** The spine: run setup, charter, choice, work, audit, freeze, report, answer and resume.
- **`choice.py`, `mode.py`.** One-mode evidence, the chooser and the hard-limit checks.
- **`delegate.py`, `plan.py`, `scheduler.py`, `s2.py`, `loadmeter.py`.** Hand out: plan, lanes, task checks, copy-back, fix rounds.
- **`org.py`, `child.py`, `contracts.py`, `orggraph.py`, `tree.py`, `functions.py`.** Divide: carve, child charters, registry, merge, spot checks, run-wide caps and the rights table.

**Control and audit**
- **`ledger.py`, `guard.py`, `gate.py`, `alarms.py`, `audit.py`.** S3 and S3\*: reservations, escape watches, the usage gate, alarms, and the code audit plus the reviewer.

**Adaptation**
- **`s4.py`, `s5.py`, `health.py`, `diagnosis.py`, `decide.py`, `protocol.py`, `restructure.py`, `checkpoint.py`, `oscillation.py`, `midwork.py`.** S4/S5 proposals and Stage 5 restructuring.
  - `protocol.py` alone is 1,645 lines.
  - Nearly all of this is fake engine only in live terms.

**The doors to the outside**
- **`adapters/`.** The only builders of `claude` and `codex` commands. `tests/test_two_doors.py` enforces this.
  - One gap: `kernel/versions.py:14` runs `git` directly, which the test doesn't scan.
- **`sandbox/`.** The only process starter: Job Objects, `safe_pytest`, `safe_node_test`, and `isolated_pytest` for hidden tests.
  - The Dockerfile, `proxy/` and `claude-config/` are stubs.

**Records and the UI**
- **`log/`.** The append-only `events.jsonl` (the single record of a run), the disposable SQLite index, and the folds the UI renders.
- **`ui/web`.**
  - Pages: Overview, Runs, Run (tabs VSM · Overview · Organisation · Timeline · Decisions · Regulation · Deliverable · Raw), New run, Tasks, Architecture, Source.
  - Seven old v1 components are now used only by tests.

**Configuration and tests**
- **`roles/*.md`, `engines.yaml`, `tasks/demo-01..11`.** Prompts, the model and tools for each role, regulation knobs, and demo tasks.
- **Tests and CI.**
  - 494 pytest tests are collected: 417 default, 61 slow and 16 live. CI runs the 478 non-live tests plus tsc, vitest and the build on every push.
  - Fake engines: `tests/fakes.py` replays real streams; `delegate_fakes.py`, `stage3_fakes.py` and `stage4_fakes.py` answer each call by its schema.

### Config and limits that shape behaviour

**Budgets**

| Setting | Value | Where | Controls |
|---|---|---|---|
| Default run budget | $2, 80 turns, 2,700 s; 900 s and 40 turns per call | `kernel/tasks.py:13-29`, `unit_runner.py:580-582` | Every free-text goal |
| Allowed budget | $0.10–$20 | `unit_runner.py:549` | New run page and CLI |
| Parent reserve / min per child | 25% / $0.50 | `engines.yaml:178-179` | Carves; nesting needs at least $1.34 left |
| Min per task | $0.05 and 8 turns | `delegate.py:157-158` | Why 62fd9a8d stopped |

**Structure**

| Setting | Value | Where | Controls |
|---|---|---|---|
| **Breaking point** | **14 decisions** (or 30,000 context tokens) | `engines.yaml:173-174`, used at `mode.py:258-260`, shown at `choice.py:235` | A delegating parent above this is "overloaded"; it is advice to the chooser. Calibrated on 2de459f0 and 1623e7fc |
| Max children per divide / coupling | 4 / 0.34 | `engines.yaml:176-177` | Hard / advice rules for groupings |
| Recursion caps | depth 3, 12 units, 8 live | `engines.yaml:187-189`, `tree.py:90-100` | Run-wide admission |
| Workers across children | 4 | `org.py:80` | Global semaphore |
| Hand-out limits | 8 tasks, 3 parallel, 1 task rework, 1 replan, 2 integration rounds | `tasks.py:24-29`, `engines.yaml:161` | Hand out |

**Retries and attempts**

| Setting | Value | Where | Controls |
|---|---|---|---|
| Rework rounds | 2 | `tasks.py:20` | Single-worker audit loop |
| Chooser attempts | 3, then work_myself | `choice.py:56` | One mode |
| Mid-work divides | 1 per unit | `midwork.py:51` | Stage 5 |
| Infra retries | 2 (infra_error only) | `unit_runner.py:950-953` | Whole-run retry |

**Regulation**

| Setting | Value | Where | Controls |
|---|---|---|---|
| S4 proposals | 2 per unit | `engines.yaml:145` | S4 |
| Health | cadence 5 s, window 120 s, thresholds per signal, 2 diagnoses per unit | `engines.yaml:147-157` | Stage 5 signals |
| Restructure limits | 3 changes, $0.50, 120 s cooldown | `engines.yaml:191-194` | Anti-oscillation |
| Renegotiation | at least 60% spent with drift of at least 0.4, or a 600 s stall; extend at most 50% | `org.py:79-80` | Commitments |
| Alarms | 3 per unit (safety/goal never suppressed) | `alarms.py:20-21` | Rate limit |
| Charter grounding | 85% match, critical words exact | `charter.py:149-150` | S5 faithfulness |

**Models and sandbox**

| Setting | Value | Where | Controls |
|---|---|---|---|
| Models | sonnet: worker, task_worker, planner, modeller, decider, contract, parent, s4, diagnosis; haiku: charter, chooser, reviewer, labeller | `engines.yaml:13-142` | Every call |
| Sandbox caps | 4096 MB, 64 processes, no CPU cap, no Docker | `manager.py:49-52` | Every process |

---

## 7. Gaps, ranked, and what to improve next

The list is ranked by impact on "VSM and VIPLAN really working". Sizes: **S** is under a day, **M** a few days, **L** a stage.

| # | Gap | Why it matters | Size | Files |
|---|---|---|---|---|
| 1 | **The root S4 → S5 loop refuses every proposal that names files** (a live bug) | S5 treats the root's missing scope as "no scope" (`s5.py:84-87`). The only live root proposal (4c54ba5d) was refused for the wrong reason, so the root cannot adapt at all. | S | `kernel/s5.py`, `tests/test_s4_s5.py` |
| 2 | **A unit that works alone is never monitored** | Health and diagnosis only run inside hand-out and divide loops (`delegate.py:707,994`, `org.py:339,958`). The default live path, a root that works itself, has no S3 monitoring or redesign. Mid-work divide depends on the worker volunteering. | S–M | `kernel/unit_runner.py` (`_execute_rounds`), `kernel/health.py`, `tests/test_health.py` |
| 3 | **No live evidence for one mode and Stage 5** | Health, diagnosis, restructure, rollback, mid-work divide, promotion, hand out and divide *chosen by the agent*, the requirement inbox, renegotiation and depth 2 all have **zero** live firings. Every earlier stage's first live run found bugs the fakes hid. | M (mostly runs) | `tasks/` (a fixed 3–5 goal suite), `docs/`, follow-up kernel fixes |
| 4 | **Recursion stops at depth 1, and divided runs don't finish** | At $2 a child can never divide again (`choice.py:159-162`). All 3 divided runs failed or never finished. 830da318 failed on checks the parent kept while owning no code, and on tests named outside the `test_dcN` rule. | M | `kernel/mode.py` (cross-cutting checks), `kernel/org.py`, `kernel/audit.py` (dc matching), `engines.yaml` defaults |
| 5 | **The algedonic channel is not a bypass** | Alarms go to the parent first and are rate-limited *away* from the root. Live, 4 of 5 went back to the unit that raised them and were "resolved" with a label. A persistent pain signal is never guaranteed to reach S5 or the human. | S–M | `kernel/alarms.py`, `kernel/s4.py:163`, `kernel/org.py` (alarm handler), `tests/test_alarms.py` |
| 6 | **Resumed calls may be double-counted** | The ledger books the CLI's `total_cost_usd`, which on a resume appears to be session-cumulative. In 62fd9a8d that is about 21% over. S3 is only as good as its numbers. | S | `kernel/unit_runner.py:288-291`, `adapters/claude_cli.py:249`, `kernel/ledger.py` |
| 7 | **Honest S-labels and current docs** | Rework and integration are tagged S4; the contract writer is S2 in one place and S5 in another; `docs/architecture.md` (shown in the UI) is still Stage 1; `vsm/` and `viplan/` are empty. The VSM tab overstates S4, the weakest system. | S | `log/events.py:60-90`, `ui/web/src/lib/stag.ts`, `engines.yaml` comments, `docs/architecture.md`, `vsm/README.md`, `viplan/README.md` |
| 8 | **TASCOI and identity are filled with placeholders and never used** | Features end up listed as suppliers, and nothing reads the fields back. VIPLAN step 1 and S5 identity are the anchors for everything else. | S–M | `kernel/charter.py:70-107, 165-191`, `roles/charter.md`, `roles/contract_writer.md`, `kernel/s5.py` |
| 9 | **S4 has no outside and no future; the S3–S4 homeostat is one-way** | Without an environment model there is no S4 in Beer's sense, and no balance between "now" and "then". | L | `kernel/s4.py`, a new `kernel/environment.py`, `kernel/decide.py`, `kernel/health.py`, `roles/s4.md`, `ui/web/src/run/vsm/*` |
| 10 | **No real resource bargain** | Each child gets an equal split by formula, and renegotiation has never fired. Autonomy is just a budget slice, not autonomy traded for accountability. | M–L | `kernel/org.py` (`_carve_shares`, `_commitments`), `kernel/contracts.py`, `kernel/mode.py`, `roles/parent.md` |
| 11 | **VIPLAN unfolding is shallow** | Units are split greedily by folder; customer and time drivers are unused; the functions table is a keyword-mapped rights matrix; the planner ignores the activity graph. | L | `kernel/activities.py`, `drivers.py`, `mode.py`, `functions.py`, `delegate.py`, `plan.py` |
| 12 | **S1 structural discretion and continuous S2** | When dividing, code picks the parts. Siblings coordinate only through a registry, and a sibling that was notified of a change is re-checked only at integration. | M | `kernel/choice.py`, `roles/chooser.md`, `kernel/org.py`, `kernel/delegate.py`, `kernel/s2.py` |
| 13 | **Small loose ends** | After an infra retry the UI holds the wrong run id (`unit_runner.py:950-953`). Unused: `RETRYABLE` (`adapters/base.py:36`), `delegate.decide()`, `s4.enqueue_requirement_change`, 5 declared-but-never-logged events. The two-doors test misses `kernel/versions.py`. Seven dead v1 UI components. | S | as listed |

### Quick wins (days)
- **#1** root S5 scope bug.
- **#2** monitor a unit that works alone.
- **#5** algedonic bypass.
- **#6** cost accounting for resumed calls.
- **#7** honest labels and docs.
- **#8** TASCOI that means something.
- **#13** loose ends.

Together they make the live system honest about what it does and close the two bugs that silently switch regulation off.

### Bigger design work (stages)
- **#3** a live evidence campaign. It is cheap in code but costs money and time, and it should come *before* more mechanism.
- **#4** recursion that really nests and finishes.
- **#9** an outward S4 and a two-way homeostat.
- **#10** a real resource bargain.
- **#11** a real VIPLAN unfolding and functions table.
- **#12** S1 structural discretion and continuous S2.

### Later
- **Stage 6 (learning).** Recalibrating the breaking point (14 / 30k, from two runs), the coupling limit and the health thresholds only makes sense once #3 has produced a live corpus wider than today's: about 39 Claude runs, almost all in one domain.
