# Codex sign-in: investigation and decision (Stage 0b, step 9)

Machine: Windows 11, codex-cli **0.177.4** (`C:\Users\Parth\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe`).
The Codex desktop app is installed and running alongside it.
No token value was printed or copied anywhere during this investigation. Only key names,
lengths, timestamps and SHA-256 prefixes were looked at.

## What the host sign-in looks like
- `OPENAI_API_KEY` and `CODEX_API_KEY` are **not set** in the process, User or Machine environment.
- `~/.codex/auth.json` has `auth_mode: "chatgpt"`, `OPENAI_API_KEY: null`,
  `tokens.{id_token, access_token, refresh_token, account_id, …}` and `last_refresh`. It is a
  ChatGPT subscription login, not an API key.
- The access token (a JWT) is valid for **10 days** from issue, and the id token for 1 hour.
- `~/.codex/` holds a lot more than the sign-in:
  - `config.toml` with plugins and marketplaces, MCP servers, a `notify` hook into the desktop app's computer-use helper, `[windows] sandbox = "elevated"`, memories and multi-agent;
  - a global **`AGENTS.md`**, which changes the reply style and pulls in `RTK.md`;
  - ~300 profile `*.config.toml` files, skills, sessions, memories and sqlite state.

  Pointing runs at the host home would load all of that into every agent.

## Answers to the brief's questions

**1. Does Codex write to its home folder during a run?** Yes, a lot. A single `codex exec` in a
fresh `CODEX_HOME` created:
- `sessions/YYYY/MM/DD/rollout-*.jsonl` (needed by `exec resume`), `logs_2.sqlite`, `goals_1.sqlite`, `memories_1.sqlite`, `queue_1.sqlite`;
- `models_cache.json`, `cache/codex_apps_*`, `skills/.system/*` (built-in skills it installs itself), `plugins/cache`, `installation_id`;
- `.sandbox/` (sandbox logs) and `.sandbox-bin/` (a copy of the sandbox command runner).

`--ephemeral` stops the session files, but then `exec resume` has nothing to resume, so we
don't use it.

**2. Does a run refresh or rewrite `auth.json`?** Not while the sign-in is fresh. In every probe
and every run, the per-run copy's SHA-256 was identical before and after. OpenAI's docs
(learn.chatgpt.com/docs/auth and its CI/CD page) say Codex refreshes in two cases:
- when `last_refresh` is older than **about 8 days**;
- when a request gets a **401**, on a refresh-and-retry path.

After a refresh it writes the new tokens and `last_refresh` back to `auth.json`.

**3. Does refreshing a copy break the host's sign-in?** It can. The docs say not to "share the
same file across concurrent jobs or multiple machines" and to reseed when "another machine or
concurrent job rotated the token first". So refresh tokens rotate. If a copy refreshes, the
host's refresh token may be spent, and the host is logged out at its next refresh. **I did not
test this deliberately: testing it could log the host out.**

**4. Safest way to share.** Follow the docs' own pattern for ephemeral runners: seed a copy,
run, and *write back the refreshed file*. **We deliberately don't do the write-back** (the
user asked that the host file is never written). Instead, two guards make a refresh almost never
happen inside a copy, and if one does, we warn.

## Decision (implemented in `adapters/codex_cli.py`)
1. **A per-run `CODEX_HOME`** at `var/codex-home/<run_id>/`. It holds a *copy* of the host
   `auth.json` and a `config.toml` we write, and nothing else. Host config, `AGENTS.md`, plugins,
   MCP servers, memories, hooks and the notify helper are never loaded.
   - The folder is outside `%TEMP%` on purpose: Codex refuses to set up its helper binaries
     under the system temp folder.
   - `--ignore-user-config` isn't needed, because the only config in that home is ours.
2. **Freshness guard.** Before a run, the adapter reads the host `last_refresh`. If it is older
   than **7 days** (Codex refreshes at ~8), the run is refused with `auth_error`: "open Codex or
   run any codex command on this machine once so it refreshes". `auth_error` is never retried.
   The access token lasts 10 days and runs last minutes, so a copy never reaches the 8-day mark.
3. **API-key guard.** If `auth.json` holds an API key, or isn't a ChatGPT login with a refresh
   token, the run is refused with `auth_error` (subscriptions only).
4. **No write-back; warn instead.** The host `~/.codex/auth.json` is only ever *read*. After
   each invocation and at the end of the run, the adapter (`check_refresh`) compares the copy's
   hash with what it seeded. If the copy changed (Codex refreshed it, for example on a 401), it
   logs one WARNING notice per run (`data.auth_refresh`) saying the host file was left
   untouched and that `codex login` fixes it if Codex on this machine later says you're logged
   out. The refreshed copy is deleted with the home.
5. **Cleanup.** The per-run home, including its credential copy, is deleted when the run ends.
   A test asserts that no `var/codex-home/*` folder outlives its run, and the leak scan now
   also looks for the `~/.codex/auth.json` token values in `var/runs` and `var/logs`.
6. `OPENAI_API_KEY`, `CODEX_API_KEY` and `ANTHROPIC_API_KEY` are stripped twice, by the adapter
   and by the executor. No `--trust` and no `--dangerously-bypass-approvals-and-sandbox`.

Residual risk: a 401 inside a run could still trigger a refresh. If the refresh token rotates,
the host's copy may be spent and the user may need `codex login`; the warning tells them so.
That is the price of never writing to the host file, and the freshness guard makes it rare.
**Concurrent Codex runs**: each holds its own copy; with the freshness guard none should
refresh, and any that does only warns. Stage 0 runs one at a time anyway.

## Sandbox findings on this Windows host (why `config.toml` looks the way it does)
- **A fresh home has the Windows sandbox off.** With no `[windows] sandbox` setting, the log
  says `Windows sandbox selection: disabled` and the workspace is read-only, so the agent can't
  even create `hello.txt`. `[windows] sandbox = "elevated"` (the host already had it set up)
  makes `workspace-write` work. Commands run as a separate local sandbox user
  (`CodexSandboxUsers` group) with a restricted token.
- **`codex exec` has no one to approve anything.** The default approval policy asks, and exec
  rejects those requests ("approval request failed"). We set `approval_policy = "never"`, so
  anything outside the sandbox simply fails.
- **By default the whole `%TEMP%` is writable**, and our run folders live in `%TEMP%`. A probe
  wrote `..\outside.txt` successfully. With `exclude_tmpdir_env_var = true` and
  `exclude_slash_tmp = true`, writes outside the run folder are denied (verified for `..\` and
  for `C:\Users\Parth\`). The agent instead gets its own TEMP (`<run>\agent-tmp`, added as a
  writable root).
- **The network is off:** `network_access = false`. Python's `urlopen` fails with WinError 10013.
  This is enforced by the sandbox itself, which is stronger than the Claude side.
- **The sandbox user can't read the user profile.** That breaks:
  - our uv venv's `python.exe`, a trampoline into `%APPDATA%\uv\python`: "uv trampoline failed to spawn Python child process: permission denied";
  - git's `~/.config/git/ignore`.

  Fixes:
  - Codex runs get their own Python, `%TEMP%\vsm-runs\_agent-python`, a venv built once from `C:\Python314` (readable by `BUILTIN\Users`) with `pytest==9.2.0`, first on PATH;
  - `HOME` is pointed at the run folder.
- **`tempfile.mkdtemp` creates owner-only folders.** Folders the sandbox user makes this way
  (e.g. `.pytest_cache`) can't be read or deleted by us. Codex runs set
  `PYTEST_ADDOPTS=-p no:cacheprovider` and have their own TEMP outside `work/`. The sandbox
  cleanup now reports undeletable paths instead of crashing.
- **Resume inherits everything from the config.** `exec resume` takes no `--sandbox` or `-C`, so
  it re-reads our `config.toml` (sandbox, network, writable roots) and the process cwd.
  Verified: on a resumed turn the network was still blocked and writes outside were still denied.

## Real stream samples
`docs/sample_codex_stream.jsonl` is the brief's `codex exec --json --sandbox workspace-write
"create hello.txt"`, run in a fresh git repo with our per-run home. Related samples:

| file | contents |
|---|---|
| `docs/sample_codex_readonly_stream.jsonl` | the same command before the sandbox fix (rejected approvals) |
| `docs/sample_codex_resume_stream.jsonl` | `exec resume <thread_id> -` |
| `docs/sample_codex_schema_stream.jsonl` | `--output-schema` + `-o` |
| `docs/sample_codex_failed_stream.jsonl` | unknown model: `error` + `turn.failed` |
