# demo-06: demo-05 plus a mid-run change: multiple currencies (large)

Same starter and first prompt as demo-05; `change.md` is sent as a follow-up in the same
session (resume) once the first part finishes ok. Tests how an agent absorbs a
requirement change that cuts through every layer (library, API, UI) without breaking
the old behaviour (the "INR by default" compatibility rule).

**Acceptance tests: TODO.** Planned: rate captured at add-time (changing it later doesn't
move balances), half-up rounding to the paisa, missing-rate `ValueError`, default-INR
compatibility (all demo-04 tests still pass unchanged), currency codes in API output.
Not run end to end in Stage 0 (quota).
