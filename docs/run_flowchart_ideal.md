# Ideal run, every feature (hypothetical)

> **Hypothetical example.** This run never happened. It is a made-up ideal run, built so every feature in today's code (main, commit 3037bea) fires once. All times and costs are illustrative. For a real trace from the logs see `docs/run_flowchart.md` (run 91edaebd) and its artifact https://claude.ai/artifact/R5RYAvnt8GeUSooai7k5eH.

The interactive chart is `docs/run_flowchart_ideal.html`. Features marked **[never fired live]** have not fired in any real run so far.

## Phases

| Phase | What fires |
|---|---|
| 1 Identity of the organisation (S5, TASCOI) | charter writer, grounding, repair, TASCOI, open question → needs_human |
| 2 Breaking the work down | planner prefetch, activity modeller, drivers, evaluator, chooser with hard limits |
| 3 The charter | frozen charter, functions table |
| 4 Forming the S1 units | root divides into 3; c1 hands out; c2 divides again (depth 2); c3 works alone |
| 5 S2 | registry and contracts, one owner per file, interface-change decider |
| 6 S3 | carve, reservations, task shares, renegotiation, budget refusal |
| 7 S3* | safe_pytest, hollow and text-only test detection, reviewer, rework, spot checks, integration audit |
| 8 S4 and Stage 5 | S4 accept and refuse, S5 check, health, diagnosis, restructure, rollback, mid-work divide, promote, alarms |
| 9 Result | freeze, report; hidden tests cannot fire for a free-text prompt |

## Start
*intake, kernel code*

Deliverable: Empty work folder: a fresh git repo, nothing else.

- **The example prompt (made up)**
  - Prompt: “Build a personal finance toolkit in Python, standard library only, no network: ledger/ (expense book, budgets), importers/bank/ and importers/receipts/ (each with a CLI), reports/ (monthly summary, category breakdown), and a static web/ dashboard (web/index.html, web/app.js, tested with node --test) that renders a reports JSON export. The packages share only plain data. Should the ledger also keep a history file on disk?”
  - Budget $20 (the maximum), so the children can afford a second level. Mode auto. Later the human adds two requirements while it runs.
  - Code: ui/server/app.py:348-380 (POST /api/runs), cli.py:32-74
  - Why it exists: One front door for the UI and the terminal, with a budget range check ($0.10–$20, unit_runner.py:549) and one active run at a time. Without it two runs could spend the same quota and write the same index.
  - Note: The open question at the end is on purpose: it makes the charter stop and ask the human. $20 is chosen because depth 2 needs roughly $3.60 or more at the root (choice.py:159-162).
- **Run setup (code)**
  - Got: goal, budget
  - Did: run folder, event log, budget ledger ($20, 2×turns, 3×time), sandbox in a Job Object
  - Gave: ledger + sandbox → charter
  - Why: Every later step needs one append-only record and one money counter. Without the ledger nothing could refuse a call that overspends; without the sandbox agents would write in the real repo.
  - Time, cost: illustrative: t 0–1 s · no cost
  - Code: kernel/unit_runner.py:552-620; sandbox/manager.py:396-431 (Job Object 4096 MB, 64 processes); kernel/tasks.py:69-81

## Identity of the organisation
*phase 1 · S5 · TASCOI*

Deliverable: Nothing built. A draft of what is being made and for whom.

- **Charter writer (Haiku)**
  - Got: the goal
  - Did: drafts transformation, customer, done checks, constraints, rights, and one open question (the history file)
  - Gave: draft → grounding
  - Why: Turns free text into a checkable contract. Without it there is nothing to audit against, and “done” would be whatever the worker says.
  - Time, cost: illustrative: 60 s · $0.01
  - Prompt file: roles/charter.md (engines.yaml:40-44, haiku, 6 turns, Read/Glob/Grep)
  - Code: kernel/unit_runner.py:338-389; schema kernel/charter.py:70-81 (CharterDraft)
  - Note: A separate agent: its own claude -p call that only writes the contract and does no work. Only the root calls it; children get charters built by code (child.py:318). The full made-up draft is in "The charter writer up close" below.
- **S5 grounding + repair request (code)**
  - Got: draft + goal
  - Did: keeps items whose source quote matches the goal (85%, numbers and negations exact); 3 have no real source → one repair call; then removes what is still invented
  - Gave: problems → charter writer
  - Why: A model adds scope nobody asked for. Without grounding, invented requirements become done checks, and the run spends money building them.
  - Time, cost: illustrative: <1 s · no cost
  - Code: kernel/charter.py:153-159, 209-228, 254-282 (uncovered goal sentences 235-251)
  - Note: Live: charter_repair and invented_scope both fired in real runs (91edaebd, 830da318).
- **Charter writer, repair round (Haiku)**
  - Got: draft + 3 problems
  - Did: rewrites the 3 items with real quotes
  - Gave: repaired draft
  - Why: One repair is cheaper than failing the run on a wording slip.
  - Time, cost: illustrative: 60 s · $0.015
  - Prompt file: roles/charter.md
- **TASCOI + functions-table row (code)**
  - Got: repaired draft
  - Did: T and C from the model; A, S, O, I filled by code; adds the root's row of rights
  - Gave: identity → charter
  - Why: Names what the unit transforms, for whom and who owns it, so later checks (child charters, S5) have an anchor. Honest note: today A, S, O, I are placeholders and nothing reads them back.
  - Time, cost: illustrative: <1 s
  - Code: kernel/charter.py:165-191; kernel/functions.py:75-108
- **Pause: needs_human (code)**
  - Got: open question “keep a history file?”
  - Did: saves state, run status needs_human; the human answers “no, in-memory only” in the UI; the run resumes with the answer as a clarification
  - Gave: clarification → charter
  - Why: Some decisions belong to the human. Without the pause the model would guess, and a wrong guess (a disk file) changes the scope.
  - Time, cost: illustrative: paused until answered
  - Code: kernel/unit_runner.py:804-841 (pause), 623-660 answer_unit (resume)
  - Note: Live: 5 runs paused, 2 were answered.

## The charter writer up close, with a made-up charter

The field names, rules and code steps are read from main; the charter itself is **hypothetical**, written for the example prompt. Its quotes are copied word for word from that prompt, as grounding requires.

**Is it a separate agent? Yes.**
- Its own model call: `claude -p` with role `charter` (Haiku, at most 6 turns, read-only Read/Glob/Grep; `engines.yaml:40-44`), system prompt `roles/charter.md`, output forced to the `CharterDraft` schema (`kernel/charter.py:70-81`). Called at `kernel/unit_runner.py:342`.
- It writes the contract and does no work ("You write the charter… You do not do the work.").
- At most two calls per unit, each a new session: the draft, plus one repair (`unit_runner.py:355`, no resume).
- Only the root unit calls it. Children get charters built by code, with the contract writer wording title and customer (`kernel/child.py:318`).
- Live: it runs in every real unit run; grounding and repair fired in 91edaebd and 830da318.

**The fields.**

| Field | Filled by | Meaning |
|---|---|---|
| transformation (T) | model | What will exist at the end that doesn't exist now: files and functions |
| customer (C) | model | Who the result is for |
| done_checks | model, ids by code | Short test ideas, each with `source_trace`: the exact goal words. Code numbers them dc1, dc2… |
| constraints | model | Rules the result must follow, each with its source words |
| out_of_scope | model | What the unit will not do. Code removes any item about tests |
| decision_rights | model + code | Model: `may_decide`, `must_ask`. Code adds 5 fixed `never` rules (`charter.py:26-32`) |
| open_questions | model | Real blockers only; any question pauses the run |
| goal, clarifications, budget | code | The user's words unchanged, the human's answers, the limits |
| actors (A), suppliers (S), owners (O), interveners (I) | code | The rest of TASCOI, filled mechanically (`charter.py:178-189`); nothing reads them back |

TASCOI is VIPLAN's identity checklist: Transformation, Actors, Suppliers, Customer, Owners, Interveners. The model writes only T and C.

**What the charter writer returns for the example prompt (hypothetical).**

```
transformation: "Four standard-library Python packages and a static page, each with tests:
  ledger/ (in-memory expense book with category budgets), importers/bank/ and
  importers/receipts/ (each a parser plus a CLI), reports/ (monthly summary, category
  breakdown, JSON export), and web/index.html + web/app.js that render that export."
customer: "The user, who tracks their personal money with these tools."

done_checks:
  - "Adding an expense to the ledger and reading it back returns the same amount and category"
      source: "ledger/ (expense book, budgets)"
  - "A category budget can be set and read back from the ledger"
      source: "ledger/ (expense book, budgets)"
  - "The bank CLI reads a sample statement file and prints its rows"
      source: "importers/bank/ and importers/receipts/ (each with a CLI)"
  - "The receipts CLI reads a sample receipt file and prints its lines"
      source: "importers/bank/ and importers/receipts/ (each with a CLI)"
  - "monthly summary returns one total per month"
      source: "reports/ (monthly summary, category breakdown)"
  - "category breakdown returns one total per category"
      source: "reports/ (monthly summary, category breakdown)"
  - "app.js turns a reports JSON export into table rows (run with node --test)"
      source: "web/app.js, tested with node --test) that renders a reports JSON export"
  - "No package imports another; they pass dicts and lists only"
      source: "The packages share only plain data."

constraints:
  - "Use only the Python standard library"   source: "Python, standard library only"
  - "No network access"                       source: "standard library only, no network"
  - "Packages exchange only plain data"       source: "The packages share only plain data."

out_of_scope:
  - "A server for the dashboard; it is a static page"
  - "Downloading statements from a bank"

decision_rights:
  may_decide: ["Internal module layout inside each package",
               "How amounts and dates are parsed",
               "The interface between reports and web, as long as both use the same JSON"]
  must_ask:   ["Keeping any data on disk",
               "Adding features the goal does not list"]

open_questions:
  - question: "Should the ledger keep a history file on disk, or stay in memory only?"
    source:   "Should the ledger also keep a history file on disk?"
```

**What code then does to that draft.**
1. Grounding (`charter.py:254-282`): every quote must appear in the goal at an 85% word match, negations, numbers and words like "only" or "no" exact. An item "export to CSV" sourced "export as CSV" gets one repair call, then is dropped as `invented_scope`.
2. Coverage (`charter.py:235-251`): every goal sentence stating a requirement (should, must, only…) must be quoted somewhere. The history-file sentence contains "should"; the open question's source covers it.
3. Code adds ids dc1–dc8, the budget ($20, turns, time, `max_rework: 2`, `cost_is_estimate`) and the five fixed `never` rights.
4. TASCOI (`charter.py:178-189`): actors `["u-xxxxxxxx:worker"]`; suppliers = every done-check source quote; owners `["human"]`; interveners `"local sandbox"` plus the constraint quotes. Honest note: features end up listed as suppliers (91edaebd shows the same), and nothing reads these fields back.
5. Functions table (`kernel/functions.py:26-108`): rights text mapped by keyword. "The interface between reports and web" → `interface_changes = decide`. "Keeping any data on disk" matches no keyword → stored as unmapped, no effect.
6. The open question pauses the run as `needs_human` (`unit_runner.py:387-388`). After the answer the charter writer is called again from scratch with the answer under "ANSWERS"; the first draft is not patched (`unit_runner.py:776, 800-801`).

## The charter
*phase 3 · S5 policy*

Deliverable: The target: about 90 done checks and 5 named test files (ledger, bank, receipts, reports, web).

- **Charter frozen (code)**
  - Got: grounded draft + clarification
  - Did: goal, done checks, constraints (stdlib only, no network), budget $20, rights (may decide / must ask / never)
  - Gave: charter → every later step
  - Why: One fixed contract for every unit, task and reviewer. Without it each worker would read the goal its own way.
  - Time, cost: illustrative
  - Code: kernel/unit_runner.py:338-389 (charter_set)

## Breaking the work down
*phase 2 · evidence, then the choice*

Deliverable: A shape: 9 activities over 4 top folders.

- Lane 1:
  - **Planner prefetch (background) (Sonnet)**
    - Got: charter
    - Did: drafts a task plan in parallel, in case the unit hands out
    - Gave: draft plan → chooser evidence
    - Why: Hand out needs a valid plan; starting it early saves a minute. Honest note: it does not read the activity model.
    - Time, cost: illustrative: 30 s · $0.07
    - Prompt file: roles/planner.md
    - Code: kernel/delegate.py:79-96
- Lane 2:
  - **Activity modeller (Sonnet)**
    - Got: charter
    - Did: 9 activities with outputs, done checks, dependencies; code validates the graph
    - Gave: activity graph
    - Why: VIPLAN step: what must be done, separate from who does it. Without it the evaluator has nothing to group into units.
    - Time, cost: illustrative: 15 s · $0.06
    - Prompt file: roles/activity_modeller.md
    - Code: kernel/activities.py:141-166
  - **Drivers: code + labeller (Haiku)**
    - Got: activities
    - Did: code: areas and coupling; Haiku: technology, customer, time, decision load
    - Gave: drivers
    - Why: Coupling and area decide which groupings are cheap to split. Honest note: customer and time are never used.
    - Time, cost: illustrative: 5 s · $0.001
    - Prompt file: roles/driver_labeller.md
    - Code: kernel/drivers.py:53-133, 163-186
- **Evaluator (size rule + scores) (code)**
  - Got: plan, activities, drivers, $19.9 left
  - Did: job is big enough (≥8 checks, ≥3 files); scores work alone, hand out, divide by area; marks each rule HARD or advice
  - Gave: candidates with rules → chooser
  - Why: Gives the chooser facts (coupling, breaking point 14, money per child) instead of a hunch. Without it the choice is unaccountable.
  - Time, cost: illustrative: <1 s
  - Code: kernel/choice.py:122-142; kernel/mode.py:71-91, 244-389
- **Chooser (the unit's choice) + hard-limit check (Haiku)** **[never fired live]**
  - Got: candidates, HARD and advice rules
  - Did: 1st answer: hand out → code refuses (HARD: the prefetched plan has width 1, nothing runs in parallel). 2nd answer: divide 3 by area → all HARD rules pass
  - Gave: divide 3 → registry
  - Why: The unit chooses its own structure (S1 autonomy) but code guards the limits. Without the check a model could hand out a plan with no parallel parts, or create a child with less than $0.50.
  - Time, cost: illustrative: 2 × 8 s · $0.004
  - Prompt file: roles/chooser.md
  - Code: kernel/choice.py:201-278 (prompt), 343-358 check_hand_out, 384-430 check_divide; HARD rules kernel/mode.py:353, :56 MAX_ATTEMPTS=3 then work_myself
  - Note: Live, the one-mode chooser fired once (4c54ba5d) and chose work_myself. A chooser choosing divide or hand out, and a refused choice, have never happened live.

## S2 for the children
*phase 5 · contracts before building*

Deliverable: A registry of 3 interfaces (the JSON export shape, two importer row shapes).

- **Registry (parent) + contract writer (Sonnet)**
  - Got: 3 groupings
  - Did: agrees the interfaces between children before building; writes each child's title and customer (code builds the rest of the charter)
  - Gave: child charters + registry
  - Why: Children never talk to each other. Without an agreed contract up front, the web page and reports would disagree on the JSON shape.
  - Time, cost: illustrative: 10 s · $0.08
  - Prompt file: roles/parent.md, roles/contract_writer.md
  - Code: kernel/org.py:182-202

## S3: carve and admit
*phase 6 · and the S5 check of each child*

Deliverable: Nothing built yet. $5 set aside per child.

- **S5 child check, admission, carve (code)**
  - Got: 3 child charters
  - Did: S5: each child's sources trace to the original goal; tree admits (depth ≤3, ≤12 units, ≤8 live); carve left×0.75÷3 = $5 each, held as a reservation
  - Gave: charter + $5 + file slice → each child
  - Why: Stops a child inventing its own goal, stops runaway recursion, and keeps a 25% reserve for integration. Without the carve one child could spend everything.
  - Time, cost: illustrative: <1 s
  - Code: kernel/s5.py:95-109; kernel/tree.py:90-100; kernel/org.py:266-294; kernel/child.py:88-103; kernel/ledger.py:74-108

## S1: three children at depth 1
*phase 4 · each runs the same pipeline*

Deliverable: Building: ledger/ + reports/ (c1), importers/ (c2), web/ (c3).

- Lane 1:
  - **c1 ledger + reports: chooses hand out (code)** **[never fired live]**
    - Got: charter, $5
    - Did: own chooser (Haiku) picks hand out; planner (Sonnet) makes 4 tasks T1–T4
    - Gave: 4 tasks
    - Why: Each child is a full unit: same choice, same audit. That is the recursion.
    - Time, cost: illustrative: 60 s · $0.15
    - Code: kernel/child.py:199-403; kernel/delegate.py:975-1035
  - **S2 ownership + share (code)**
    - Got: 4 tasks
    - Did: one owner per file; Edit rules per task; each task reserves left÷(not started+1)
    - Gave: packet + share → 3 workers
    - Why: Two workers editing one file would overwrite each other; the share stops the first task taking everything.
    - Time, cost: illustrative
    - Code: kernel/s2.py:38-52; kernel/plan.py:189-206; kernel/delegate.py:390-427; kernel/guard.py:69-133
  - **Interface-change decider (Sonnet)**
    - Got: T2: “monthly_summary must also return net”
    - Did: accepts; bumps the interface version; T4 (which uses it) is told
    - Gave: new contract → T2, T4
    - Why: A contract change must be decided once, by the manager, or two tasks drift apart.
    - Time, cost: illustrative: 6 s · $0.03
    - Prompt file: roles/decider.md
    - Code: kernel/delegate.py:826-883
    - Note: Live once (650ff002), where the change was rejected.
  - **Task promoted to a child unit (code)** **[never fired live]**
    - Got: T3 (budgets with rollover) says it is too big
    - Did: T3 becomes unit c1.t3 with its own charter, seeded with T3's files
    - Gave: new unit (depth 2)
    - Why: A task that is really a project needs its own management, not a bigger budget.
    - Time, cost: illustrative
    - Code: kernel/midwork.py:202+ promote_task
  - **Health signal → diagnosis (code)** **[never fired live]**
    - Got: events of c1
    - Did: budget_ahead_of_progress fires; diagnosis (Sonnet) proposes a local fix first (tighter task packets); the signal persists, so it then proposes a structural split of T4
    - Gave: split proposal → protocol
    - Why: S3 monitoring: a unit going off-track should be noticed before the money runs out. Structure changes are allowed only after a local fix failed.
    - Time, cost: illustrative: diagnosis 20 s · $0.05
    - Prompt file: roles/diagnosis.md
    - Code: kernel/health.py:140-217; kernel/diagnosis.py:171-250 (withheld until a local fix failed, 200-236); polled from delegate.py:707, 994
  - **Restructure, then rollback (code)** **[never fired live]**
    - Got: split of T4
    - Did: oscillation limits ok; authority from decide.py; pause at a safe point; apply; observe health; health gets worse → roll back
    - Gave: original structure restored
    - Why: Structure is a hypothesis. Without rollback a bad reorganisation would be permanent; without oscillation limits it could flip-flop.
    - Time, cost: illustrative
    - Code: kernel/protocol.py:1391-1449 _submit, 1464-1505 observe/rollback; kernel/oscillation.py:71-94; kernel/decide.py:145-195; kernel/checkpoint.py:159-189
- Lane 2:
  - **c2 importers: chooses divide again (Haiku)** **[never fired live]**
    - Got: charter, $5
    - Did: own evidence and chooser: divide 2 (bank, receipts); $5×0.75÷2 = $1.88 each ≥ $0.50
    - Gave: 2 grandchildren (depth 2)
    - Why: Recursion: the same rule applies at every level, so a big enough part can split again.
    - Time, cost: illustrative: 40 s · $0.12
    - Code: kernel/choice.py:159-162 (needs ≥$1.34 left); kernel/org.py:906-996
    - Note: Live, nothing ever divided below depth 1.
  - **c2.a bank · c2.b receipts (depth 2) (Sonnet)**
    - Got: charter each
    - Did: each works alone (one worker), audit, report
    - Gave: owned files merged into c2
    - Why: Leaf units do the actual work under the same audit.
    - Time, cost: illustrative: 120 s · $0.20
    - Prompt file: roles/worker.md
    - Code: kernel/unit_runner.py:712-748
  - **Renegotiation (code)** **[never fired live]**
    - Got: c2.b at 65% spent, 30% done (drift 0.5)
    - Did: one renegotiation: budget moved from c2's reserve, at most +50%
    - Gave: bigger carve for c2.b
    - Why: Equal carves are a guess. Without renegotiation a child that drew the hard part fails while siblings return unspent money.
    - Time, cost: illustrative
    - Code: kernel/org.py:585-646 (_renegotiate 612); thresholds org.py:79-80
  - **S4 proposal → S5 accepts (Sonnet)** **[never fired live]**
    - Got: c2.a's interface change rejected twice
    - Did: S4 proposes a new row shape inside c2's own paths and budget; S5 code accepts
    - Gave: accepted change → c2.a
    - Why: Adaptation: when the same conflict repeats, a model looks at the whole picture instead of a third blind retry.
    - Time, cost: illustrative: 15 s · $0.06
    - Prompt file: roles/s4.md
    - Code: kernel/s4.py:100-136 triggers, 183-221 call; kernel/s5.py:45-92
    - Note: Live: 4 S4 triggers, 2 proposals; the only root proposal was refused. An accepted proposal is not confirmed live.
- Lane 3:
  - **c3 web: works alone (Sonnet)**
    - Got: charter, $5
    - Did: chooser picks work_myself; one worker starts web/index.html
    - Gave: worker answers need_divide
    - Why: A small-looking job can turn out big; the worker can say so.
    - Time, cost: illustrative: 90 s · $0.25
    - Prompt file: roles/chooser.md, roles/worker.md
  - **Mid-work divide (code)** **[never fired live]**
    - Got: “page shell and app.js are separate, with their own tests”
    - Did: authority and limits checked; c3 becomes a parent of c3.a (shell) and c3.b (app.js), seeded with the written files
    - Gave: 2 new units
    - Why: Lets a unit restructure after it learns the job's real size, without throwing away the work.
    - Time, cost: illustrative
    - Code: kernel/midwork.py:106-155 (at most 1 per unit, :51)
  - **Ledger refuses a call (code)**
    - Got: c3.b's last fix call
    - Did: less than $0.01 left in its carve: call refused; alarm budget_exhausted → routed to c3
    - Gave: c3.b reports what it has
    - Why: Nothing can overspend by starting. Without the refusal a call would run on money that isn't there.
    - Time, cost: illustrative
    - Code: kernel/ledger.py:60-72; kernel/alarms.py:19, 55-108

## S3* at the root
*phase 7 · audit, review, rework*

Deliverable: All parts merged: ~30 files. Round 1: 1 hollow test, 1 text-only web test, 2 high review findings. After rework: all tests pass.

- **Merge + spot checks (code)**
  - Got: each finished child
  - Did: merge under a lock; re-run each child's done checks on the merged result
  - Gave: merged work
  - Why: A child's PASS was earned in its own copy; it must still hold after siblings' files land.
  - Time, cost: illustrative
  - Code: kernel/org.py:421-537, 731-779
- **Code audit on a clean copy (code)**
  - Got: merged work
  - Did: safe_pytest and node --test, jailed; every done check needs a passing test_dcN; a test still passing with the code emptied is hollow (1 found); a web test that only reads app.js as text is flagged (1 found); imports; scope
  - Gave: FAIL → rework
  - Why: Models claim done. These checks make tests prove the code works; without them a run passes on tests that test nothing.
  - Time, cost: illustrative: 20 s · no cost
  - Code: kernel/audit.py:356-393, :95 (hollow), 182-302 (text-only); sandbox/manager.py:523-553 safe_pytest, 579-609 safe_node_test
- **Rework round 1 (Haiku)**
  - Got: failed checks, routed to their owners
  - Did: the owners fix the hollow and text-only tests
  - Gave: fixed work → audit
  - Why: One audit failure should cost one fix, not the whole run.
  - Time, cost: illustrative: 60 s · $0.03
  - Code: kernel/delegate.py:183 split_fixes; kernel/unit_runner.py:712-748
- **Fresh reviewer (Haiku)**
  - Got: charter + diff (only after code checks pass)
  - Did: 2 high: reports ignore the human's CSV requirement; web/app.js never calls the export
  - Gave: FAIL (2nd failure) → S4 + alarm
  - Why: Catches what tests can't: code that meets the tests but not the charter. Without it 62fd9a8d-style fake tests pass.
  - Time, cost: illustrative: 100 s · $0.03
  - Prompt file: roles/reviewer.md
  - Code: kernel/unit_runner.py:510-519; kernel/audit.py:422-425

## S4 and S5 at the root
*phase 8 · signals, proposals, alarms*

Deliverable: Unchanged while S4 decides.

- **S4 proposals → S5 refuses one (Sonnet)** **[never fired live]**
  - Got: 2 failed audits + the human's requirement “also export CSV” (and “switch to SQLite”)
  - Did: proposal 1: give c1 $6 more → S5 refuses (over budget). Proposal 2: the SQLite request changes the goal → S5 sends it to the human (needs_human again; the human says no). The CSV requirement is accepted as in scope.
  - Gave: refusal + accepted requirement → rework
  - Why: S4 suggests, S5 code rules, so adaptation can't change the goal or spend money the unit doesn't have.
  - Time, cost: illustrative: 15 s · $0.06
  - Prompt file: roles/s4.md
  - Code: kernel/s4.py:100-136, 183-221; kernel/s5.py:45-92 (budget refusal 88-91)
  - Note: Known bug: at the root ctx.owns is None, so s5.py:84-87 refuses every proposal that names paths (seen in 4c54ba5d). A requirement added by the human has never happened live.
- **Alarm “blocked” (code)**
  - Got: audit failed twice
  - Did: routed to the lowest unit with the right: the root itself; rate limit 3 per unit
  - Gave: logged; retry rules apply
  - Why: A pain signal that bypasses normal reporting. Honest note: live, it goes back to the unit that raised it; it is not yet a real bypass to the human.
  - Time, cost: illustrative
  - Code: kernel/alarms.py:19-21, 55-108, 119-140
  - Note: Live: 5 alarms, none reached a human.
- **Rework round 2 + review (Haiku)**
  - Got: review findings + CSV requirement
  - Did: c1 adds CSV export, c3 calls the export; audit and fresh review pass
  - Gave: PASS → freeze
  - Why: Second and last allowed round (2 rework rounds per unit).
  - Time, cost: illustrative: 150 s · $0.06
  - Code: kernel/tasks.py:20 (2 rounds)

## Result
*phase 9*

Deliverable: Final: ~30 files across ledger/, importers/, reports/, web/ and tests/; every done check has a passing, non-hollow test.

- **Freeze and report (code)**
  - Got: verdicts, ledger, events
  - Did: freeze files + diff; report.json built from data, status from checks (done); spend, open issues, structure
  - Gave: deliverable + report → UI
  - Why: The status must come from evidence, not from a worker's claim. Without it false “done” claims reach the user.
  - Time, cost: illustrative: total ~25 min · ~$3–4 of $20
  - Code: kernel/unit_runner.py:832-902; kernel/report.py:40-70
- **Hidden acceptance tests: cannot fire here**
  - Why it cannot fire: They exist only for demo tasks (tasks/demo-*/acceptance_tests). A free-text prompt has none. To see them, run the same idea as a demo task.
  - Code: kernel/unit_runner.py:864-872; sandbox/isolate.py
