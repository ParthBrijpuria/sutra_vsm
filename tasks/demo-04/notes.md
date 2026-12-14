# demo-04: expense-sharing app from scratch (large)

A from-scratch build against a precise, behaviour-only spec: users, groups, membership
changes, three split types with paisa-exact rounding rules, balances, direct settle-up and
suggested settlements. Big enough that a single agent has to plan, and later stages can
decompose it (models / splits / settlement as separate units).

Acceptance tests check behaviour only, with the edge cases from the brief: ₹100 three ways,
empty groups, a member leaving (only at zero), plus percentage rounding, float rejection
and the "at most n-1 payments" bound. Reference: tests/reference/demo-04/.
Too large to run end to end in Stage 0 (quota); task-checked only.
