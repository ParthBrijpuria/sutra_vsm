# demo-09: three independent tools (Stage 3 unfold demo)

Added in Stage 3 after the rules rightly refused to split demo-05/06: those are one
coupled system (the API serves the UI and the tests span both). Here the three packages
share nothing: no imports, separate folders, separate tests. Each has a library and a
command line, so the job is big enough that one delegating manager would carry many
tasks. Auto mode decides; nothing is forced. Acceptance tests check library behaviour only.
