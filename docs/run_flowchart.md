# One run, step by step: a mental map from prompt to result

*Source of the page `docs/run_flowchart.html` (open it in a browser for the flowchart, the phase bands, the deliverable lane and a detail panel per box). This file carries the same content as text. Read only: taken from the event logs in `var/logs/`, `var/runs/<run>/report.json` and the raw call logs, and from the code at the runs' commit 2266685. No code was changed and no run was started.*

**Why these runs.** 91edaebd is the richest run that ended `done` with its audit passed: it handed work out to 4 tasks, failed its first review, ran a fix round and passed, and it is the only such run with hidden acceptance tests. No run that divided into child units ever reached `done`, so the second chart is 830da318, the divided run that got furthest, on the same prompt and the same code.

**91edaebd in figures.** done · audit passed in round 2 · $0.4605 of $12 (CLI estimate) · 754.5 s wall clock (run_finished says 1,026.74 s: the sum of overlapping call durations) · 15 `claude -p` calls (12 Haiku, 3 Sonnet), 128 turns · 224/224 own tests · hidden acceptance tests 23/24.

## What surprised me in the trace

- **The reviewer found the bug the hidden test caught, twice, and let it through.** Both reviews flagged that monthly totals count split rows one by one (dc15). They rated it "medium", and only "high" findings fail an audit or reach a fixer. The hidden test that failed (23/24) is exactly that bug.
- **Same prompt, same code, different charter.** The charter writer's first draft had 65 done checks; its repair round grew it to 106. Sixteen minutes later run 830da318, with the identical goal and commit, ended with 60. The structure evaluator and the planner both work from that list.
- **Planning cost more than building.** The 3 Sonnet calls that modelled and planned the work cost $0.2466 (54%). The 7 Haiku worker calls that wrote all 18 files and 224 tests cost $0.1249 (27%). The two reviews took 225 s of the 754 s run.

## Phases at a glance

| Phase | 91edaebd | 830da318 |
|---|---|---|
| 1 Identity of the organisation (S5, TASCOI) | yes: charter writer, grounding, TASCOI filled | yes: charter writer twice, 1 invented item removed |
| 2 Breaking the work down | yes: 6 activities, drivers, code chose hand out | yes: 10 activities, divide forced |
| 3 The charter | yes: 106 done checks, rights, $12 budget | yes: 60 done checks |
| 4 Forming the S1 units | yes: 4 tasks, 3 parallel workers | yes: 3 child units (2 handed out tasks, 1 worked alone) |
| 5 S2 | yes: one owner per file, 10 interfaces; decider never needed | yes: registry with 0 interfaces, child slices |
| 6 S3 | yes: budget shares per task | yes: $2.9613 carved per child, budget returned |
| 7 S3* | yes: kernel audit, reviewer FAIL, fix round, PASS | yes: children passed; root audit failed 3 times |
| 8 S4 | no: only fires on a 2nd failed audit, a new requirement, a rejected interface or a missing dependency; none occurred | yes: fired once, ran out of turns, no proposal |
| 9 Result | yes: done, 18 files, hidden 23/24 | yes: failed, hidden 24/24 |

## Run 91edaebd: done

### Start

*kernel code.* **Deliverable at this point:** Empty work folder: a fresh git repo holding only the task's starter README.md.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 1 | What the user asked for | | “Build three independent Python packages for personal money tracking using only the standard library. Put the code under ledger/, importers/ and reports/. The packages exchange plain data and have no imports between them. …” | Task demo-11, 11,153 characters (4 sections: ledger, bank importer, receipt importer, reports). Budget $12, 1,200 turns, 10,800 s. Model: haiku for charter, workers and reviewer. Mode: auto. 24 hidden tests. | | run_started #0, unit_started #1 |
| 2 | Run setup (code) | task demo-11 | made the run folder, the event log, a fresh git work folder and the budget ledger; Windows Job Object caps 4096 MB, 64 processes | goal + ledger → charter writer | t 0.0–0.7 s · no model, no cost | sandbox_created #2, limits_set #3 |

- **What the user asked for:** code `cli.py (vsm run --task …), kernel/unit_runner.py run_unit`; The log records task demo-11, model_requested haiku and work_mode_requested auto, not the command line. It was most likely started as `vsm run --task demo-11 --model haiku` (inferred). The goal text is tasks/demo-11/prompt.md at commit 2266685, identical to the goal in the unit_started event. The task file has changed since; this is the text the run received.
- **Run setup:** code `kernel/unit_runner.py run_unit; sandbox/manager.py`

### Identity of the organisation

*phase 1 · S5 · TASCOI.* **Deliverable at this point:** Nothing built yet. Only words: what is being made, and for whom.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 3 | Charter writer (Haiku) | the goal text | drafted what to make, for whom, 65 done checks, 18 constraints and decision rights | draft charter → S5 grounding | t 0.8–65.4 s · $0.0102 · 2 turns · 17.3k out tokens | call_started #4, call_finished #37 |
| 4 | S5 grounding (code) | the draft and the goal | kept only items that quote the goal almost word for word; 11 had no real source (10 done checks, 1 constraint) | 11 problems → charter writer, one repair | t 70.2 s · no cost | charter_repair #38 |
| 5 | Charter writer, repair round (Haiku) | its draft + the 11 problems | rewrote the charter: 106 done checks and 20 constraints, 41 checks more than the first draft | repaired draft → grounding again | t 70.2–167.7 s · $0.0182 · 2 turns · 29.5k out tokens | call_started #39, call_finished #101 |
| 6 | Identity (TASCOI) filled in (code) | repaired draft | T and C come from the model. A, S, O, I are filled mechanically: one actor, 100 goal quotes as suppliers, owner “human”, the sandbox and constraints as interveners. 1 goal sentence has no check. | identity → charter | t 172.3–176.6 s · no cost | uncovered_goal #102, charter_set #103 |

- **Charter writer:** prompt file `roles/charter.md (role charter, tools Read/Glob/Grep)`
- **S5 grounding:** code `kernel/charter.py ground() (MATCH_RATIO 0.85, line 150 at 2266685)`
- **Charter writer, repair round:** prompt file `roles/charter.md`; A new session, not a resume (resumes: null). It was asked to fix 11 items and returned a much larger charter.
- **Identity (TASCOI) filled in:** code `kernel/charter.py ground_tascoi (line 165 at 2266685)`; The single actor named is the unit's worker, but the job was done by 4 task workers. Features end up listed as suppliers. No later step reads these fields back.

### The charter

*phase 3 · S5 policy · came before phase 2 in this run.* **Deliverable at this point:** The target is fixed: 106 done checks (dc1–dc106) and 4 named test files: tests/test_ledger.py, test_bank.py, test_receipts.py, test_reports.py.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 7 | Charter frozen (code) | grounded draft + TASCOI | goal, 106 done checks, 20 constraints, 4 out-of-scope items; budget $12 · 1,200 turns · 10,800 s · 2 rework rounds; rights: 5 may decide, 4 must ask, 5 never | charter → every later step | t 176.6 s · no cost | charter_set #103 |
| 8 | Functions table (code) | the rights text | mapped rights to 7 functions by keywords: 6 “decide”, goal change “never”; 5 lines matched no keyword | rights row v1 → stored | t 176.7 s · no cost | functions_table #104 |

- **Charter frozen:** code `kernel/unit_runner.py _charter (line 314 at 2266685)`
- **Functions table:** code `kernel/functions.py KEYWORDS (line 30 at 2266685)`; Inferred from the code: the table is consulted when a unit makes children or acts outside its row. No child was made in this run, and no event shows it being consulted.

### Breaking the work down

*phase 2 · activities, drivers, the choice.* **Deliverable at this point:** A shape, not files: 6 activities over 3 top folders (ledger/, importers/, reports/).

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 9 | Activity modeller (Sonnet) | the charter | 6 activities: ledger; bank library; bank CLI + tests (needs the library); receipt parser; receipt CLI + tests (needs the parser); reports | activity graph, width 4 → code check: valid | t 176.9–186.6 s · $0.0621 · 2 turns · 1.4k out tokens | call_started #105, call_finished #111, activities_proposed #112, activities_accepted #113 |
| 10 | Complexity drivers: code, then the driver labeller (Haiku) | 6 activities | code found 3 areas and 6 links, all inside importers/; Haiku labelled technology, customer, time and decision load (receipt parser “high”) | drivers → structure evaluator | t 186.6–190.7 s · $0.0011 · 2 turns | call_started #114, call_finished #123, drivers_set #124 |
| 11 | The unit's choice (code) | 106 checks, 6 activities, drivers, $11.91 left | scored 3 ways: work alone −4.00 (one worker overloaded); hand out +1.50; divide into 3 by folder +0.39, refused: handing out needs only ~12 decisions, under the breaking point of 14 | “hand out” → planner | t 190.7 s · no cost · no chooser agent in this version | unfold_decision #125 |

- **Activity modeller:** prompt file `roles/activity_modeller.md`
- **Complexity drivers: code, then the driver labeller:** prompt file `roles/driver_labeller.md`; code `kernel/drivers.py`; The customer and time labels are logged but the evaluator does not use them (docs/architecture_walkthrough.md §5).
- **The unit's choice:** code `kernel/unit_runner.py _choose_mode (368–393), kernel/org.py decide_structure (20), kernel/mode.py evaluate (237) at 2266685`; In this code the choice is made by code alone. The one-mode chooser agent (Haiku) was added later.

### Forming the S1 units

*phase 4 · S1.* **Deliverable at this point:** On paper: 4 tasks that will write 18 files.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 12 | Planner (Sonnet) | the charter | 4 tasks, each owning its files: T1 ledger, T2 bank importer, T3 receipt importer, T4 reports; no task waits for another | plan → plan check | t 190.8–205.5 s · $0.0716 · 2 turns · 2.3k out tokens | call_started #126, call_finished #136 |
| 13 | Plan check (code) | the plan | 9 problems: tasks provide functions the interface list does not name | 9 problems → planner | t 205.6 s · no cost | plan_proposed #137 |
| 14 | Planner, repair round (Sonnet) | its plan + 9 problems, same session resumed | listed all 10 interfaces; same 4 tasks | valid plan → kernel | t 205.7–220.8 s · $0.1129 as logged · 2 turns | call_started #138 (resumes ad67256e), call_finished #144, plan_proposed #145 |
| 15 | Plan accepted, mode fixed (code) | valid plan | task graph of 4 tasks, width 4, no dependencies; work mode “delegate”: the task is large and the plan has width 4 | 4 tasks → S2 and S3, then 3 workers | t 220.8 s · no cost | plan_accepted #146, work_mode_chosen #147, load_sample (plan accepted) |

- **Planner:** prompt file `roles/planner.md`
- **Plan check:** code `kernel/plan.py, kernel/delegate.py decide (75 at 2266685)`
- **Planner, repair round:** prompt file `roles/planner.md`; This call resumed round 0's session. The walkthrough (§2.5) found that resumed calls appear to be booked at their whole-session cost, so $0.1129 may include part of round 0's $0.0716 (inferred, not proven).
- **Plan accepted, mode fixed:** code `kernel/unit_runner.py _choose_mode; kernel/loadmeter.py`

### S2 coordination

*phase 5 · file ownership, interfaces.* **Deliverable at this point:** interfaces.json with 10 entries, read-only for every worker (a kernel file, not part of the deliverable).

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 16 | File ownership and interface registry (code) | task graph | one owner per file: T1 4 files, T2 6, T3 5, T4 3. Each worker may edit only its own files. The 10 interfaces go to interfaces.json for all to read. | owned files + interfaces → each worker's packet | t 220.8–221.7 s · no cost | plan_accepted #146 (owns), call_started #155–157 (permission.allowed) |
| 17 | Interface-change decider · side (not in the flow) | | *Did not happen: no worker asked to change an interface, so the decider (Sonnet) was never called. Workers never talk to each other; they only see interfaces.json.* | | | no interface_change or decider call in the log |

- **File ownership and interface registry:** code `kernel/s2.py edit_rules (45 at 2266685); kernel/plan.py`
- **Interface-change decider:** code `kernel/delegate.py (decider path)`

### S3 resources

*phase 6 · budget carve, reservations.* **Deliverable at this point:** Still nothing built. $11.72 of $12 left after planning.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 18 | Budget shares (the ledger) (code) | $11.72 and 1,192 turns left | each task that starts gets what is left ÷ (tasks not started + 1), keeping room for the audit: T1, T2, T3 get $2.3448 and 237 turns each. 3 run at once; T4 waits. | budget + turn cap → each worker's call | t 221.4–221.6 s · no cost | task_started #152 #153 #154 (reserve_usd, reserve_turns) |

- **Budget shares (the ledger):** code `kernel/delegate.py _share (267–287 at 2266685); kernel/ledger.py reserve/settle`; The share becomes the call's --max-budget-usd and --max-turns. No task came near its share: the largest task call cost $0.0274.

### S1 units at work

*phase 4 continued · 3 workers in parallel.* **Deliverable at this point:** 18 files, 211 tests passing: ledger/ (4 files, 50 tests), importers/bank/ (6 files, 52), importers/receipts/ (5 files, 65), reports/ (3 files, 44).

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 19 | T1 ledger · worker W1 (Haiku) · lane 1 | packet: 41 done checks, 4 owned files | wrote ledger/ and its tests; fixed one wrong expected value in its own test; 50 pass | “done” → task check | t 221.6–339.3 s · $0.0237 · 17 turns | task_started #152, call_started #155, call_finished #434, task_finished #435 |
| 20 | T1 check (code) · lane 1 |  | 50/50 tests, 3 modules import, tests fail without its code | 4 files copied back | t 344.7–344.9 s | task_check #450, merge_done #451 |
| 21 | T4 reports · worker W1 (Haiku) · lane 1 | packet: 10 done checks; $3.5053 | wrote reports/ and its tests; fixed a wrong Decimal method name; 44 pass | “done” → check | t 345.3–421.8 s · $0.0145 · 13 turns | task_started #456, call_started #457, call_finished #571, task_finished #572 |
| 22 | T4 check (code) · lane 1 |  | 44/44, not hollow | 3 files copied back | t 427.2–427.4 s | task_check #574, merge_done #575 |
| 23 | T2 bank importer · worker W2 (Haiku) · lane 2 | packet: 27 done checks, 6 owned files | wrote importers/bank/ and tests. One write to importers/core.py was refused: not its file. Fixed 2 wrong test expectations; 52 pass | “done” → check | t 221.7–362.9 s · $0.0274 · 19 turns | task_started #153, call_started #156, permission_denied #352, call_finished #516, task_finished #517 |
| 24 | T2 check (code) · lane 2 |  | 52/52, 5 modules import, not hollow | 6 files copied back | t 369.9–370.2 s | task_check #529, merge_done #530 |
| 25 | T3 receipt importer · worker W3 (Haiku) · lane 3 | packet: 28 done checks, 5 owned files | wrote importers/receipts/ and tests; fixed 1 wrong test expectation; 65 pass | “done” → check | t 221.7–358.1 s · $0.0243 · 14 turns | task_started #154, call_started #157, call_finished #500, task_finished #501 |
| 26 | T3 check (code) · lane 3 |  | 65/65, 4 modules import, not hollow | 5 files copied back | t 367.0–367.2 s | task_check #522, merge_done #523 |

- **T1 ledger · worker W1:** prompt file `roles/task_worker.md`
- **T1 check:** code `kernel/taskcheck.py; kernel/delegate.py`
- **T4 reports · worker W1:** prompt file `roles/task_worker.md`
- **T2 bank importer · worker W2:** prompt file `roles/task_worker.md`; The refusal is the S2 file fence working live: the claude -p permission list allowed Edit only on T2's own 6 files.
- **T3 receipt importer · worker W3:** prompt file `roles/task_worker.md`; This grammar choice is what the reviewer later rated high: the goal's grammar has an optional “= LINE_TOTAL”.

### S3* audit

*phase 7 · checks, fresh reviewer, rework.* **Deliverable at this point:** Round 1: 18 files and 211/211 tests, but 6 high gaps (signatures, receipt grammar, an extra CLI flag). After fixes to 7 files: 224/224 tests.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 27 | Kernel audit, round 1 (code) | the merged work, on a clean copy | own tests 211/211; every done check has a passing test named for it that needs the code; 14 modules import; all 18 files inside the folder | pass → the reviewer is called | t 427.4–442.6 s · no cost | check_result #578 #579 #580 #581 |
| 28 | Reviewer, round 1 (fresh session) (Haiku) | charter + diff, files read-only | 9 findings, 6 high: receipt grammar misses “= LINE_TOTAL”; add_recurring signature; changed defaults; extra keys in budget_status; bank amounts read “O” as 0; an extra --date-format flag | FAIL + findings → fix routing | t 442.8–556.6 s · $0.0296 · 7 turns | call_finished #685, review_findings #686, audit_verdict #687 |
| 29 | Fix routing (code) | the findings | sent each high finding to the task that owns the file: T1 3, T2 2, T3 1. The 3 medium findings went to no one. | fix packets + new shares ($2.90 each) → 3 workers | t 557.0 s · integration round 1 | integration_round #688, task_started #696 #697 #700 |
| 30 | T1 fix · W1 (Haiku) · lane 1 | 3 findings | fixed the add_recurring, add and set_budget signatures and the budget_status keys; 53 pass | “done” → check | t 557.4–621.6 s · $0.0173 · 17 turns | task_started #696, call_finished #865, task_finished #866 |
| 31 | T1 check (code) · lane 1 |  | 53/53 | 2 files copied back | t 626.3–626.6 s | task_check #868, merge_done #869 |
| 32 | T2 fix · W2 (Haiku) · lane 2 | 2 findings | “O” no longer read as 0; removed --date-format; 52 pass | “done” → check | t 557.4–578.8 s · $0.0074 · 12 turns | task_started #697, call_finished #798, task_finished #799 |
| 33 | T2 check (code) · lane 2 |  | 52/52 | 3 files copied back | t 584.8–585.2 s | task_check #820, merge_done #822 |
| 34 | T3 fix · W3 (Haiku) · lane 3 | 1 finding | item lines accept “= LINE_TOTAL”; 75 pass | “done” → check | t 557.6–597.2 s · $0.0103 · 11 turns | task_started #700, call_finished #844, task_finished #845 |
| 35 | T3 check (code) · lane 3 |  | 75/75 | 2 files copied back | t 605.7–606.0 s | task_check #847, merge_done #848 |
| 36 | Kernel audit, round 2 (code) | the merged work, clean copy | 224/224 tests; done checks, imports and scope all pass | pass → the reviewer | t 626.6–638.9 s · no cost | check_result #872 #873 #874 #875 |
| 37 | Reviewer, round 2 (fresh session) (Haiku) | charter + diff | 9 findings, none high: 4 medium (one again: monthly totals count split rows one by one, dc15) and 5 low | PASS → freeze | t 639.1–750.5 s · $0.0301 · 6 turns | call_finished #978, review_findings #979, audit_verdict #980 |

- **Kernel audit, round 1:** code `kernel/audit.py code_checks (116 at 2266685)`
- **Reviewer, round 1 (fresh session):** prompt file `roles/reviewer.md`; code `kernel/audit.py verdict (154): one high finding fails the audit`
- **Fix routing:** code `kernel/delegate.py, around line 683 at 2266685: `if f.get("severity") != "high": continue``; This is where the dc15 bug was dropped: it was rated medium, so it was never sent to T1.
- **T1 fix · W1:** prompt file `roles/task_worker.md`; A new session (resumes: null), with the findings in its packet.
- **T2 fix · W2:** prompt file `roles/task_worker.md`
- **T3 fix · W3:** prompt file `roles/task_worker.md`
- **Kernel audit, round 2:** code `kernel/audit.py code_checks`
- **Reviewer, round 2 (fresh session):** prompt file `roles/reviewer.md`

### S4 (did not happen in this run)

*phase 8 · signals, adaptation.* **Deliverable at this point:** Unchanged.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 38 | S4: did not happen in this run · side (not in the flow) | | *In this code S4 is called only on a second failed audit, a requirement added by the human, a rejected interface change or a missing dependency. The audit failed once; none of the others happened. Health signals and diagnosis were not in the code yet. No alarm was raised.* | | | no s4_triggered, s4_proposal, alarm_raised or requirement_received event |

- **S4: did not happen in this run:** code `kernel/s4.py audit_feedback → _observe(…, threshold=2) (114–164 at 2266685); kernel/health.py and diagnosis.py do not exist at 2266685`; report.json alarms: total 0. The requirement inbox (s4.requirements) is checked by code after each audit; no event is written when it is empty, so that it was empty is inferred.

### Result

*phase 9 · report and deliverable.* **Deliverable at this point:** Final: 18 files, +2,867 lines, 0 deleted; 224/224 own tests; hidden acceptance tests 23/24.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 39 | Freeze and report (code) | the audit verdict and checks | froze 18 files (+2,867 lines). Status comes from the checks, not from any worker: done. Spent $0.4605 of $12, 128 of 1,200 turns. The 9 non-high findings are kept as open issues. | report.json + diff → UI | t 751.1–751.4 s · no cost | freeze_done #981, unit_report #982, unit_finished #983 |
| 40 | Hidden acceptance tests (code) | the 18 files + 24 tests the agents never saw | 23/24 pass. The failure: monthly totals with a mixed-sign split (income 23.00, expected 20). The reviewer had flagged it twice as medium. Logged as a mismatch; status stays done by design. | tests.json → UI; run closed | t 751.4–754.5 s · no cost | tests_checked #984, report_mismatch #985, run_finished #986, sandbox_deleted #987, run_closed #988 |

- **Freeze and report:** code `kernel/unit_runner.py (756–790 at 2266685), kernel/report.py build (40)`
- **Hidden acceptance tests:** code `sandbox/isolate.py isolated_pytest; kernel/unit_runner.py (hidden tests never change the status)`; run_finished reports duration_s 1026.74: that is the sum of the 15 call durations (unit_runner.py:923), which overlap. The wall clock from run_started to run_closed is 754.5 s.

## Run 830da318: the divided run that got furthest, and failed

### Start

*same goal, same code.* **Deliverable at this point:** Empty work folder.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 1 | Same prompt, divide forced | | “Build three independent Python packages for personal money tracking …” (identical 11,153 characters) | Task demo-11 at 2266685, 16 minutes after 91edaebd. Mode unfold (forced), $12, model haiku. | | run_started |

- **Same prompt, divide forced:** work_mode_requested is "unfold", so the divide was forced: the walkthrough says it was started with --mode unfold (the log records the mode, not the command). The goal text is byte-identical to 91edaebd's.

### Identity and charter

*phases 1 and 3 · S5.* **Deliverable at this point:** 60 done checks (91edaebd had 106 for the same text).

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 2 | Charter writer ×2 + grounding (Haiku) | the goal | 1 item repaired, 1 invented item removed → 60 done checks | charter → evidence | t 0–80.8 s · $0.0151 · 4 turns | call_finished ×2, charter_repair, invented_scope, charter_set, functions_table |

- **Charter writer ×2 + grounding:** prompt file `roles/charter.md`

### Breaking the work down

*phase 2.* **Deliverable at this point:** 10 activities over 3 folders.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 3 | Activities (Sonnet), drivers (Haiku), choice (code) (Sonnet + Haiku) | charter | 10 activities; divide in 3 by folder +2.13, hand out +0.70, alone −7.00. The root keeps 5 “cross-cutting” checks (dc34, dc57–dc60) but owns no code. | “divide” → registry | t 81–98.5 s · $0.0611 | activities_accepted, drivers_set, unfold_decision, work_mode_chosen |

- **Activities (Sonnet), drivers (Haiku), choice (code):** prompt file `roles/activity_modeller.md, roles/driver_labeller.md`

### S2 coordination

*phase 5.* **Deliverable at this point:** No interfaces agreed before building.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 4 | Registry (parent) + contract writer, both Sonnet (Sonnet) | 3 groupings | 0 interfaces agreed; wrote the title and customer of each child charter | child charters → S5 + S3 | t 98.5–105.7 s · $0.0787 | parent_context, registry_version, call_finished ×2 |

- **Registry (parent) + contract writer, both Sonnet:** prompt file `roles/parent.md, roles/contract_writer.md`

### S5 check + S3 carve

*phase 6.* **Deliverable at this point:** $2.9613 and 297 turns set aside for each child.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 5 | Child charters checked, budget carved (code) | 3 child charters | S5: each traces to the original goal, accepted. S3: $2.9613 and 297 turns carved for each child. | charter + carve + file slice → each child | t 108.5–112.0 s | s5_decision ×3, budget_carved ×3, unit_created ×3 |

### S1: three child units

*phase 4 · each runs the same pipeline.* **Deliverable at this point:** 28 files after merges: c1 10, c2 10, c3 3, then 5 parent test files. Children's own tests: 105, 84, 18.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 6 | c1 ledger/ · 26 checks (Sonnet + Haiku) · lane 1 | its charter, $2.96 | handed out 5 tasks; review 4 findings, 0 high: PASS | 10 files merged | t 110.7–401.4 s · $0.1902 | charter_set, plan_accepted (5 tasks), audit_verdict PASS, child_report, merge_done |
| 7 | c2 importers/ · 26 checks (Sonnet + Haiku) · lane 2 | its charter, $2.96 | handed out 3 tasks; review FAIL, 2 high (one is the same receipt grammar gap); fixed T3; PASS | 10 files merged | t 112.0–595.5 s · $0.2152 | plan_accepted (3 tasks), audit_verdict FAIL, integration_round, audit_verdict PASS, child_report, merge_done |
| 8 | c3 reports/ · 3 checks (Haiku) · lane 3 | its charter, $2.96 | small job: worked alone, one worker; PASS | 3 files merged | t 111.4–195.9 s · $0.0191 | unfold_decision execute, audit_verdict PASS, child_report, merge_done |

- **c1 ledger/ · 26 checks:** Its planner and activity modeller were Sonnet; its 5 task workers and reviewer Haiku.
- **c3 reports/ · 3 checks:** Small job (3 checks): no activity model, one Haiku worker and a Haiku reviewer.

### S3* at the root

*phase 7.* **Deliverable at this point:** 207/207 tests, then 397 with 8 failing, all in tests/parent/ and all on c2's dedupe.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 9 | Spot checks (code) | merged work | each child's done checks pass on the merged result | → root audit | t 621.4–640.0 s | spot_check ×3 |
| 10 | Root audit, round 1: FAIL (code) · **failed here** | merged work | 207/207 tests, but no test for dc34, dc57, dc58, dc59, dc60: the checks the root kept for itself | fix → parent worker | t 662.1 s | check_result, audit_verdict FAIL |
| 11 | Parent fix worker: asks, nobody hears (Haiku) · **failed here** | the 5 missing checks; may edit tests/parent/ only | wrote 5 test files; found that c2's dedupe accepts floats; could not edit importers/; answered need_help with a question. No needs_human event: it never reached a human. | tests → audit | t 663–868 s · $0.0364 · 26 turns | call_finished (status need_help), parent_fix |
| 12 | Root audit, round 2: FAIL (code) · **failed here** | merged work + parent tests | 389/397 tests; the same 5 checks still have no test_dcN-named test. Alarm “blocked”, routed back to the root itself. | → S4 | t 901.3–901.6 s | audit_verdict FAIL, alarm_raised, alarm_routed, alarm_resolved "retry rules apply" |

- **Parent fix worker: asks, nobody hears:** prompt file `roles/worker.md`

### S4

*phase 8.* **Deliverable at this point:** Unchanged.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 13 | S4: out of turns (Sonnet) · **failed here** | the two failed audits | ended error_max_turns after 2 turns; no proposal, so S5 had nothing to rule on | nothing | t 901.6–911.0 s · $0.1171 | s4_triggered, call_finished (out_of_turns) |

- **S4: out of turns:** prompt file `roles/s4.md`; This one call cost more than all nine Haiku task workers of the run together. A later commit (8f7385e) gave S4 4 turns.

### S3* again

*phase 7, round 3.* **Deliverable at this point:** Unchanged: 8 tests still failing.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 14 | Parent fix worker, round 2 (Haiku) | the same failures | “I made no changes”: the defects are in c2's file, outside its paths | → audit | t 911–1004 s · $0.0070 | call_finished (status failed) |
| 15 | Root audit, round 3: FAIL (code) · **failed here** | same work | 389/397; no rounds left | → report | t 1041.6 s | audit_verdict FAIL |

### Result

*phase 9.* **Deliverable at this point:** Frozen: 28 files, +4,064 lines. Hidden tests 24/24 pass.

| # | Who | Got | Did | Gave | Time, cost | Events |
|---|---|---|---|---|---|---|
| 16 | Report: failed (code) · **failed here** | verdicts | “the integration audit still fails after 2 fix round(s)”. Spent $0.7399 of $12. Yet the 24 hidden tests all pass. | report.json | t 1042.2–1044.7 s | unit_report, unit_finished, tests_checked 24/24, run_finished |

- **Report: failed:** Root cause, read from the log: the root kept 5 checks while owning no code; the gate only counts tests named test_dcN; the real bug it found sat in a finished sibling's file; the question never reached a human; S4 ran out of turns. Later commits 59abe13 and 8f7385e address parts of this (per docs/architecture_walkthrough.md §3.1).

## What is read and what is inferred

Read from the logs: every time, cost, token count, turn count, model id, test count, file list, finding and decision string. Read from the code at commit 2266685: why S4 did not fire, how budget shares are computed, that only high findings are routed. Inferred, and marked as such in the panels: the exact command that started each run (the log records the task, model and mode, not the command line); that the requirement inbox was checked and empty (no event is written for an empty check); that the Sonnet planner's repair round cost may include round 0's tokens (resumed session); the role prompt file for each call (named from the role, following `adapters/claude_cli.py`; the files may have changed since commit 0b3dcf7, which this run used).

