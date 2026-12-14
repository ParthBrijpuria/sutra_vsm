# demo-11: expense book + independent importers + reports (Stage 4 unfold demo)

Stage 4 step 10 needs a goal with two levels of independent work. The root has three areas:
`ledger/`, `importers/` and `reports/`. Inside `importers/`, bank CSV and receipt text each need
their own parsing, validation, output and CLI work, with no links between them. The importers
child should face enough work to unfold again on its own. Auto mode decides at both levels.
Nothing is forced and no rule changed. Acceptance tests check library behaviour only.

Re-run change (after live run 7977e7ac): the evaluator refused the root unfold because the model
labelled the ledger's decision load "low" (plain bookkeeping). The ledger now carries decisions of
its own: budgets with rollover, and recurring schedules with month-end clamping and idempotent
posting. The demo changed; no rule did. The ledger acceptance tests (3 old + 8 new) pass against a scratch reference.

Second re-run change (after live run 830da318, root unfold asked): inside the importers child both
sub-packages listed the shared empty `importers/__init__.py`, which glued them into one area. The goal
now makes `importers` a namespace package (no shared file). The demo changed; no rule did.
