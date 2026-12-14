# demo-02: fix a balance-calculator bug (small)

Demonstrates working in an existing codebase from a bug report: read code, find two
interacting defects (payer credited a share instead of the full amount; unrounded
Decimal division), reuse an existing helper, add a regression test. In later stages this
is the typical S1 task whose result an S3* audit would spot-check.
