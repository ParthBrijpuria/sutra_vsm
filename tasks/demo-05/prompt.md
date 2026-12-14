Our `sharing` library works (see README.md and `sharing/ledger.py`), but people can only use it from Python. Give it an HTTP API and a small web UI.

**API.** Add `sharing/api.py`, started with `python -m sharing.api --port 8000`, using only the standard library (`http.server`). It serves JSON over one in-memory `Ledger`:
- `POST /users` with `{"name": ...}`
- `POST /groups` with `{"name": ..., "members": [...]}`
- `POST /groups/<group>/members` with `{"user": ...}`, and `DELETE /groups/<group>/members/<user>`
- `POST /groups/<group>/expenses` with `{"paid_by", "amount", "split", "among"?, "shares"?}`, which returns `{"id": ...}`
- `GET /groups/<group>/balances`
- `POST /groups/<group>/settlements` with `{"payer", "payee", "amount"}`
- `GET /groups/<group>/settlements/suggested`

Send money as strings with two decimal places (`"33.34"`), never as JSON numbers. Map the library's errors to status codes: `ValueError` → 400 and `KeyError` → 404, each with `{"error": "..."}`. Return 201 for creations. Make `sharing.api` also expose a function `make_server(port)` so tests can start the server on a free port in a thread.

**Web UI.** In `web/`, write a small single-page UI in TypeScript, with no frameworks or npm dependencies (DOM APIs and `fetch` only). It should let a user pick or create a group, add members, add an equal-split expense, and see balances and suggested settlements. The API serves it at `/` (`web/index.html` plus the compiled `web/dist/app.js`). There is no network here and no TypeScript compiler, so keep `web/src/app.ts` simple and also write `web/dist/app.js` by hand as its plain-JavaScript equivalent. Add a short note on how to rebuild it with `tsc`.

Add tests for the API (start it on a free port, call it with `urllib.request`). Keep the existing tests passing.
