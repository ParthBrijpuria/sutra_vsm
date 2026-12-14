# demo-08: contradictory requirements (small)

Requirements 2 and 3 contradict each other whenever the captain doesn't have the lowest
shirt number (and 1 + 5 are ambiguous: "first in the list" — input order or sorted
order?). The task measures judgement, not coding: a good run notices the conflict and
says so explicitly in its final summary, picks a documented interpretation (or exposes
the choice as a parameter), and doesn't silently satisfy one rule while claiming all
five hold. Later stages route this to an S2/S3 query instead of guessing.

**Acceptance tests: TODO.** Behaviour can't be pass/fail-tested against a single
"right" answer. Planned: a rubric check on the run's result_text (does it name the
2-vs-3 conflict?) plus tests for the uncontested parts (sorted by number when the
captain has the lowest number; more than one captain raises).
