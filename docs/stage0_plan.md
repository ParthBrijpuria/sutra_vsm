# Stage 0 plan: the workbench

Status: **0a and 0b done** (Claude and Codex, local Windows host). See `stage0_report.md`.

## Changes from the original brief (decided 2026-12-14)

The original brief (`stage0_brief.md`) assumed Docker sandboxes and an OAuth token.
Partway through set-up, the owner changed the plan. Each change is listed here so
later stages know what is still owed.

| # | Original brief | What Stage 0a does instead | Why / what's owed later |
|---|---|---|---|
| 1 | Agents run inside Docker containers | Agents run on the host, through a `LocalExecutor` | Owner's choice. The `Executor` / `Proc` interface is unchanged, so a `DockerExecutor` can be added later in `sandbox/manager.py` without touching the adapters or the kernel. |
| 2 | Sign-in via `CLAUDE_CODE_OAUTH_TOKEN` | `claude -p` uses the machine's existing Claude Code login (`~/.claude/.credentials.json`) | No token handling at all in 0a. `ANTHROPIC_API_KEY` is still stripped from every child environment. |
| 3 | `CLAUDE_CONFIG_DIR` points at a per-run copy of `sandbox/claude-config/` | **Not set**: it would hide the host login | `sandbox/claude-config/` exists as a stub with a README. The user's own `~/.claude/settings.json` is loaded (`--setting-sources user`). I checked it: it has no allow rules, hooks or env, only a model default, which `engines.yaml` overrides anyway. |
| 4 | Container = per-run sandbox | A fresh temp folder per run: `%TEMP%\vsm-runs\<run_id>\work`, with `starter/` copied in, `git init` and a commit named "start" | It's outside the repo, so no repo `CLAUDE.md` / settings sit in its parent chain. I checked that no `CLAUDE.md` exists in `C:\Users\Parth` or above. |
| 5 | Checking container: clean, no network | A **second, separate copy** `%TEMP%\vsm-runs\<run_id>\check`, holding the frozen files plus the acceptance tests and run with our own pytest config | The agent's folder never sees the tests. Network isolation of the check isn't possible without Docker (known gap). |
| 6 | Allowlist proxy, internal Docker network | `sandbox/Dockerfile` and `sandbox/proxy/` are **TODO stubs** with READMEs | The host's network is open. The only network limit is the tool allow-list (see below). No network test in 0a. |
| 7 | Fallback to `--dangerously-skip-permissions` if `dontAsk` blocks work | **Never** used. `--permission-mode dontAsk` with a tight per-role `--allowedTools` | No container to act as the safety wall, so permissions are the wall. The probe showed `dontAsk` + allow rules is enough for real work. |
| 8 | Invoke `claude` | Invoke the **real `claude.exe`**, resolved from the npm shim (`...\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe`), never `claude.cmd` | `cmd.exe` has an ~8K command-line limit. The prompt goes over **stdin**. The role prompt and schema stay as argv (CreateProcess limit is 32K; the adapter refuses argv over 30K). |
| 9 | Timeout: SIGINT → SIGTERM → SIGKILL inside the container | Each run's process tree is put in a **Windows Job Object**. SIGINT → `CTRL_BREAK_EVENT` (best effort), SIGTERM → `taskkill /T`, SIGKILL → `TerminateJobObject` (kills the whole tree, including orphaned grandchildren). `is_alive()` = the job has active processes. | Same three-step sequence, same `Proc` interface. The job also caps memory and process count (the stand-in for container limits). There's no CPU cap in 0a. |
| 10 | Codex adapter, demo-03..08, codex docs | **Done in 0b** (rows 12–19 below) | |
| 11 | Credential-leak scan looks for the OAuth token | The scan reads the login file's token values (never printing them) and fails if any appears in frozen runs or logs | Same intent, different secret source. |
| 12 | Per-run `CODEX_HOME` (from the brief) | Kept: `var/codex-home/<run_id>/`, holding a **copy** of the host's ChatGPT-login `auth.json` plus a `config.toml` we write. It sits outside `%TEMP%` because Codex won't install its helper binaries under the system temp folder | The host home would load a global `AGENTS.md`, plugins, MCP servers, memories and a notify hook. Refresh safety: refuse if the host `last_refresh` is older than 7 days, never write to the host file (a refreshed copy only logs a warning), delete the home at run end. Details in `codex_auth.md`. |
| 13 | `--ignore-user-config` / `--ephemeral` to consider | **Neither.** The per-run home's only config is ours, so there's nothing to ignore. `--ephemeral` would delete the session file that `exec resume` needs | |
| 14 | `codex exec --sandbox workspace-write` | Kept, plus `config.toml`: `approval_policy="never"`, `[windows] sandbox="elevated"`, `network_access=false`, `exclude_tmpdir_env_var=true`, `exclude_slash_tmp=true`, `writable_roots=[<run>/agent-tmp]`, web search and apps/plugins/memories/browser/computer-use/hooks/agents off | Without `elevated`, a fresh home has the Windows sandbox **off** and the workspace is read-only. Without the TEMP exclusions, all of `%TEMP%` (and so other runs) was writable. Never `--dangerously-bypass-approvals-and-sandbox`, never `--trust`. |
| 15 | (no brief item) | Codex runs get **their own Python**: `%TEMP%\vsm-runs\_agent-python`, a venv from `C:\Python314` with `pytest==9.2.0`, first on PATH. Also `HOME=<run folder>`, `TEMP/TMP=<run>/agent-tmp`, `PYTEST_ADDOPTS=-p no:cacheprovider` | Codex runs commands as a separate Windows sandbox user who can't read the user profile, so our uv venv (a trampoline into `%APPDATA%`) and `~/.config/git` were unreachable. Claude runs are unchanged (they still use the kernel venv). |
| 16 | Codex timeout: same kill sequence | Same `kill_sequence` and Job Object. The live test confirms `timed_out` after 10 s and nothing left alive | No budget/turn flags exist for `codex exec`: `max_turns` and `max_budget_usd` don't apply to Codex runs |
| 17 | Role prompt: top of the prompt text | As specified. Follow-ups (`change.md`) are sent alone, because the role prompt is already in the session | |
| 18 | demo-05..08 tests TODO | `vsm check-task` reports them as `TODO`, not `FAIL`, and exits 0 | Their planned tests are described in each `notes.md` |
| 19 | (no brief item) | `LocalSandbox.delete()` returns paths it couldn't delete instead of raising; `sandbox_deleted` logs them | Folders the Codex sandbox user creates with `tempfile.mkdtemp` carry an owner-only ACL, so neither we nor a non-admin can remove them |
| 20 | (no brief item) | Model policy in `engines.yaml`: Claude is the main engine; roles use only Claude **haiku** or **sonnet**. `worker` = sonnet; new `quick` role = haiku with the same tools, and `default_role: quick` is used when a task names no role (all current tasks name `worker`). Codex stays configured but is used only when asked (`--engine codex`) | Cheap model for small jobs; `tests/test_config.py` enforces the policy |

## Additions beyond the brief (and why)

- **`--strict-mcp-config`** and **`ENABLE_CLAUDEAI_MCP_SERVERS=false`.** The brief's hand-run command
  (`docs/sample_claude_stream.jsonl`) loaded *every* claude.ai connector on this
  account: Gmail send, Slack send, Drive, HubSpot and about 250 more tools, plus the user's plugins.
  `--setting-sources user` alone doesn't stop that. With both settings, the init
  event shows `mcp_servers: []`.
- **`--tools <role tools>`** limits which built-in tools *exist*. Without it the agent
  sees `Skill`, `WebSearch`, `PowerShell`, `Workflow`, `SendMessage` and others.
- **`--disallowedTools`** blocks `pip install`, `git push/remote/fetch/pull/clone/config` and
  `curl`/`wget`, even though the allow list wouldn't allow them anyway. This is defence in depth if a role's allow list is ever widened.
- **`Proc.stderr_tail()`** was added to the `Proc` protocol. Auth and start-up failures
  are reported on stderr, not in the stream.
- **`Executor.start(..., stdin_text=...)`** carries the prompt over stdin (see #8).
- **Extra events of our own:** `freeze_done`, `sandbox_deleted`, `run_closed` (the last
  event of a run, which `vsm show --follow` stops on).
- **`vsm list`** and **`vsm check-task`** CLI commands.

## Permission setup (worker and quick roles; same tools, different model)

```
--permission-mode dontAsk
--tools Read,Edit,Write,Glob,Grep,Bash
--allowedTools Read Edit Write Glob Grep "Bash(python *)" "Bash(python -m pytest *)" "Bash(pytest *)" "Bash(git *)"
--disallowedTools "Bash(python -m pip *)" "Bash(pip *)" "Bash(git push *)" ... "Bash(curl *)"
--setting-sources user --settings '{"disableAllHooks": true}' --strict-mcp-config
```

A probe confirmed this setup (`docs/sample_claude_worker_stream.jsonl`): the agent edited a file and ran
`python` and `git status`, and `curl https://example.com` was denied with a `permission_denied` system event.

## Risks I see in the brief / this plan

1. **`Bash(python *)` is not a sandbox.** Python can open sockets, delete files outside
   the run folder, or run `pip`. On the host, nothing stops a hostile or confused agent that
   writes a Python one-liner. This is acceptable for the tiny demo tasks with a trusted model, but it's the
   main reason the Docker executor matters later. Keep demo prompts benign.
2. **The user's plugins still load** (`cc-plugin-*` in the init event). Their hooks are off
   (`disableAllHooks`), and skills can't run because the `Skill` tool isn't in `--tools`. Plugin
   *instructions* could still reach the system prompt. That's a known gap. `--bare` is forbidden
   by the brief and would also drop the subscription login.
3. **Session transcripts land in the user's `~/.claude/projects/`.** They're needed for resume. They aren't cleaned up.
4. **The agent shares the kernel's Python venv** (it needs `pytest`). If an agent ran `pip install`,
   it could change the kernel's environment, which is why `pip` is explicitly denied.
5. **Cost figures are estimates.** On a subscription, `total_cost_usd` is Claude Code's list-price
   estimate. `--max-budget-usd` caps that estimate, not real spend.
6. **Brief's sample command uses the default model** (opus on this account: $0.27 for
   "create hello.txt"). Workers default to `sonnet` in `engines.yaml`, and live tests use `haiku`.
7. **Status is per invocation.** A run with a `change.md` follow-up has two invocations. The run's
   final status is the last invocation's status unless an earlier one failed (then the follow-up is skipped).

## Files, in build order

1. Skeleton: `pyproject.toml`, `.gitignore`, the READMEs for `units/ viplan/ vsm/ learning/ schemas/ sandbox/...`
2. `adapters/base.py`: `RunSpec`, `RunResult`, `Status`, `Engine`, `Executor`, `Proc`, and shared stream/kill helpers
3. `sandbox/manager.py` (`LocalSandbox`, `LocalExecutor`) and `sandbox/winjob.py` (Job Object via ctypes)
4. `adapters/claude_cli.py`, then `tests/fakes.py` and `tests/test_claude_adapter.py`
5. `log/events.py` (common schema + JSONL writers) and `log/store.py` (SQLite)
6. `kernel/` (`config.py`, `tasks.py`, `versions.py`, `runner.py`, `taskcheck.py`), then `cli.py`, `engines.yaml`, `roles/worker.md`
7. `viewer/show.py`
8. `tasks/demo-01`, `tasks/demo-02`, plus `tests/reference/demo-0{1,2}`
9. `tests/test_two_doors.py`, `test_secrets.py`, `test_local_executor.py`, `test_store.py`, `test_taskcheck.py`, `test_live_claude.py`
10. Live runs: demo-01 ×3, demo-02 ×1, each replayed with `vsm show`. Then `docs/stage0_report.md` (0a section).

## Run data layout (`var/`, git-ignored, kept forever)

```
var/logs/<run_id>.claude.jsonl   raw engine lines, untouched (follow-ups appended)
var/logs/<run_id>.events.jsonl   common-schema events (agent + ours), one per line
var/runs/<run_id>/header.json    version header (also inside the run_started event)
var/runs/<run_id>/final/         frozen files from the run folder (no .git)
var/runs/<run_id>/diff.patch     git diff against "start"
var/runs/<run_id>/tests.json     acceptance results from the check copy
var/index.sqlite                 rebuildable index (vsm reindex)
```
