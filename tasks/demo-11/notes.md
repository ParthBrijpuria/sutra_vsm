# demo-11: expense book + independent importers + reports (Stage 4 unfold demo)

Stage 4 step 10 needs a goal with two levels of independent work. The root has three areas:
`ledger/`, `importers/` and `reports/`. Inside `importers/`, bank CSV and receipt text each need
their own parsing, validation, output and CLI work, with no links between them. The importers
child should face enough work to unfold again on its own. Auto mode decides at both levels.
Nothing is forced and no rule changed. Acceptance tests check library behaviour only.
