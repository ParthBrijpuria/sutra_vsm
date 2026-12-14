# demo-10: expense app + CSV import/export + report generator (Stage 3 unfold demo)

The goal that the Stage 3 re-check suggested: three areas with no shared code. `csvio` and
`reports` exchange plain dicts and JSON, never imports. Each area has several parts with real
choices (money rounding, date clamping, CSV quirks, percentage rounding, HTML escaping), so
one delegating manager would carry many decisions. demo-09 (the same shape, but smaller) lost
fairly to delegate in auto mode: 9 projected decisions, threshold 14. Auto mode decides here;
nothing is forced and no rule was changed. Acceptance tests check library behaviour only.
