# demo-05: demo-04 plus an HTTP API and a small TypeScript web UI (large)

Starter = the demo-04 reference solution (with its acceptance tests as ordinary tests), so
this task is purely "extend a working system across a language boundary". Natural
decomposition for later stages: API unit, UI unit, contract between them.

**Acceptance tests: TODO.** Planned: start `make_server(0)` in a thread and drive every
endpoint with `urllib.request` (status codes, string money, 400/404 mapping, ₹100 three
ways over HTTP); for the UI, a `tsc --noEmit` check plus a DOM smoke test. Both UI checks
need Node in the sandbox, which arrives with the Docker executor; until then only the API
part could be tested. Not run end to end in Stage 0 (quota).
