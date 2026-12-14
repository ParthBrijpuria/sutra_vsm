# Stage 0 report

**Stage 0 is done: 0a (Claude) and 0b (Codex, demo-03..08), on the local Windows host.**
Every difference from the original brief is tabulated in [`stage0_plan.md`](stage0_plan.md).
The Codex sign-in investigation is in [`codex_auth.md`](codex_auth.md), and the UI in [`ui_report.md`](ui_report.md).
Codex runs are visible in the workbench UI (`vsm ui`), which the README makes a condition of
calling a stage done.

## What was built

| Piece | Where | Notes |
|---|---|---|
| Shared interface | `adapters/base.py` | `RunSpec`, `RunResult`, `Status` (8 values), `Engine`, `Executor`, `Proc`, plus shared helpers: deadline-aware line reader, SIGINT→SIGTERM→SIGKILL `kill_sequence`, env cleaner, a small JSON-Schema checker |
| Claude adapter | `adapters/claude_cli.py` | The only file that builds a `claude` command. The prompt goes in on stdin, raw lines are saved untouched, and they're translated into the common schema |
| Codex adapter | `adapters/codex_cli.py` | The only file that builds a `codex` command. It: (1) creates a per-run `CODEX_HOME` holding a copy of the sign-in and our `config.toml`; (2) runs `codex exec --json` (or `exec resume <thread_id>`) with the prompt on stdin; (3) saves raw lines to `<run_id>.codex.jsonl`; (4) translates to the common schema; (5) sums usage over `turn.completed`; (6) maps `turn.failed`/`error` to a status; (7) warns if a run refreshed its copy of the sign-in, never writing to the host file; (8) deletes the home at run end |
| Sandbox | `sandbox/manager.py`, `sandbox/winjob.py` | `LocalSandbox` handles create → set up (`git init`, commit "start") → exec → freeze → check in a **separate copy** → delete. `LocalExecutor` gives each process an explicit minimal env inside a Windows **Job Object** (4 GB memory cap, 64-process cap, whole-tree kill). New in 0b: `agent_python_scripts()`, a Python the Codex sandbox user can execute |
| Event log | `log/events.py`, `log/store.py` | Common schema, append-only JSONL flushed per line, SQLite index rebuilt from JSONL by `vsm reindex` |
| Kernel | `kernel/` | Runs a task end to end, with the `change.md` follow-up as a resume, the config guard and the retry rule. New in 0b: an engine `cleanup()` hook, called in `finally` |
| CLI / viewer / UI | `cli.py`, `viewer/show.py`, `ui/` | `vsm run/show/list/reindex/check-task/ui`. Codex runs render with no Codex-specific UI code |
| Tasks | `tasks/demo-01..08` | 01–04 have full acceptance tests and pass task-check. 05–08 have prompts, starters and notes; their tests are **TODO** (`check-task` prints `TODO`) |

### Tasks
| task | size | what | tests | run end to end? |
|---|---|---|---|---|
| demo-01 | tiny | `split_equally` | 17, reference passes | yes (Claude ×3, Codex ×4) |
| demo-02 | small | balance bug fix | 8, reference passes | yes (Claude ×2, Codex ×1 from the UI) |
| demo-03 | medium | recurring expenses (weekly/monthly, month-end clamping without drift, leap year, `until`), reusing `to_money`/`split_equally`/`compute_balances` | 22, reference passes | yes (Codex ×1, 22/22) |
| demo-04 | large | `sharing.Ledger` from scratch: users, groups, equal/exact/percent splits, balances, member leaving only at 0.00, settle-up, suggested settlements (≤ n−1 payments), cross-group balance | 32, reference passes | no (quota, per the brief) |
| demo-05 | large | demo-04 + stdlib HTTP API + dependency-free TypeScript UI | TODO | no |
| demo-06 | large | demo-05 + `change.md`: multiple currencies with a rate captured at add-time | TODO | no |
| demo-07 | medium | `shelf`, a reading-tracker CLI (unrelated domain) | TODO | no |
| demo-08 | small | contradictory requirements (captain first vs. strictly sorted) | TODO (needs a rubric, see notes) | no |

The edge cases from the brief are covered by the acceptance tests:
- ₹100 three ways: demo-01/02/03/04;
- empty groups: demo-04;
- a member leaving: demo-04 (refused with a non-zero balance; allowed at zero; history kept; rejoining starts at zero).

## Results

**Tests**
- `pytest`: **78 offline tests pass**. New in 0b:
  - 23 Codex adapter tests replaying the real saved streams (ok, schema, failed turn, failure mapping, timeout kill, auth guards, refresh warning with the host file untouched, translator coverage);
  - the leak scan now includes the `~/.codex/auth.json` token values;
  - a test that no per-run `CODEX_HOME` outlives its run.

  The UI tests were updated, since Codex is now available, and the two-doors test still passes.
- `pytest -m live`: **6/6 Claude** (from 0a) and **5/5 Codex**:
  1. A tiny job returns `ok` with a full raw log.
  2. A schema job returns valid structured output.
  3. A 10 s timeout returns `timed_out`, with no process left in the Job Object and no stray `python` found by a process-list check.
  4. A resume continues the same thread in the same folder ("PINEAPPLE").
  5. The sandbox blocks a write to `..\outside.txt` and a network request, while allowing edits in the run folder.
- Frontend: `npm run build` (tsc + vite) and vitest 5/5 pass.
- `vsm check-task`: OK for demo-01..04, TODO for demo-05..08, exit 0. `vsm reindex` rebuilt an identical `runs` table (12 runs).

**End-to-end Codex runs** (`gpt-6.3-astra`, the engine default), each replayed with `vsm show` and in the UI:

| run | task | status | tests | turns | tokens in / cached / out | wall | note |
|---|---|---|---|---|---|---|---|
| 086af32e | demo-01 | ok | 17/17 | 1 | 56,872 / 46,976 / 947 | 72 s | before the agent-Python fix: the agent's own `python`/`pytest` calls failed inside the sandbox, but its code was right |
| 31482158 | demo-01 | ok | 17/17 | 1 | 47,876 / 38,144 / 843 | 59 s | version-recording run 1 |
| 8a728cf8 | demo-01 | ok | 17/17 | 1 | 38,012 / 28,288 / 779 | 54 s | version-recording run 2 |
| 005da33d | demo-01 | ok | 17/17 | 1 | 48,552 / 29,824 / 1,331 | 72 s | version-recording run 3 |
| 747d61ad | demo-02 | ok | 8/8 | 1 | 49,610 / 46,080 / 688 | 51 s | started from the UI's **New run**, watched live |
| a0c84319 | demo-03 | ok | 22/22 | 1 | 51,652 / 40,960 / 1,622 | 65 s | |

Claude runs from 0a (sonnet, ~$0.055 each, 18–27 s) are unchanged: e764f576, 44aabfc5, 9efab984,
73044ef7 (demo-01) and 166cb7c6, 205f56ae (demo-02), all ok.

## Versions and models (recorded in every run's `header.json` and `run_started` event)
- **Codex CLI 0.177.4**, the real `codex.exe` (`%LOCALAPPDATA%\Programs\OpenAI\Codex\bin`), from `codex --version` at run start.
  - Model: the CLI's default for this ChatGPT account, **`gpt-6.3-astra`**. `codex exec --json` doesn't name the model in its stream, so the adapter reads `turn_context.model` from the session file in the per-run home before deleting it.
  - The host's own `config.toml` picks `gpt-6.2-sol`, but we never load it.
  - `engines.yaml` keeps `codex.model: null`. Pass `--model` to pin one.
- **Claude Code 2.1.346** (`claude.exe`), `claude-sonnet-5-5` for the worker and `claude-haiku-5-5` for live tests.
- Kernel: Python 3.12.13 (uv venv), pytest 9.2.0. Codex agents: Python 3.14.5 (`C:\Python314`) in `_agent-python`, with pytest 9.2.0.
- Neither CLI's installed version is pinned: auto-update is off per run for Claude, and `check_for_update_on_startup = false` for Codex. Real pinning needs the Docker image.

## Permission setup (Codex) and why
There's no container wall on the host, so Codex's own sandbox is the wall. It turned out to be
**stronger than the Claude setup**, because it's enforced by the OS rather than by tool rules:
- Commands run as a separate Windows sandbox user with a restricted token.
- Writes are allowed only in the run folder and the agent's own TEMP.
- There's no network.

```
codex exec --json -o <home>/last_message.txt [--output-schema <home>/output_schema.json] [-m <model>]
           --sandbox workspace-write -C <run>/work -          (prompt on stdin)
codex exec resume --json -o … <thread_id> -                   (follow-ups; cwd = <run>/work)
env:  CODEX_HOME=var/codex-home/<run_id>  HOME=<run>  TEMP=TMP=<run>/agent-tmp
      PATH=<_agent-python>\Scripts;…  PYTEST_ADDOPTS=-p no:cacheprovider  NO_COLOR=1
      (OPENAI_API_KEY / CODEX_API_KEY / ANTHROPIC_API_KEY stripped twice)
config.toml (ours): approval_policy="never", sandbox_mode="workspace-write", web_search="disabled",
      [sandbox_workspace_write] network_access=false, exclude_tmpdir_env_var=true,
      exclude_slash_tmp=true, writable_roots=[<run>/agent-tmp];  [windows] sandbox="elevated";
      [features] apps/plugins/remote_plugin/memories/browser_use*/in_app_browser/computer_use/
      image_generation/hooks/goals = false;  [agents] enabled=false
```
Why each piece is there (all observed on this machine; details in `codex_auth.md`):
- **Without `[windows] sandbox="elevated"`**, a fresh home runs with the sandbox off and a read-only workspace.
- **Without `approval_policy="never"`**, exec rejects every command, because it can't ask anyone.
- **Without the TEMP exclusions**, all of `%TEMP%` was writable, including other runs' folders.
- **Not used:** `--trust`, `--dangerously-bypass-approvals-and-sandbox`, `--skip-git-repo-check` (not needed: the run folder is a git repo), `--ephemeral` (it breaks resume) and `--ignore-user-config` (the home has only our config).

## Real Codex event field names (codex-cli 0.177.4)
From `docs/sample_codex_*.jsonl` (the brief's `create hello.txt`, plus resume, schema, failed and read-only samples).

| raw `type` | fields we use | common `type` |
|---|---|---|
| `thread.started` | `thread_id` (this is the session id for `exec resume`) | `session_started` |
| `turn.started` | none | `notice` |
| `item.completed` · `agent_message` | `item.text`, `item.phase` (`commentary` / `final_answer`) | `message` (the last one is `result_text`) |
| `item.completed` · `reasoning` | `item.text` | `thinking` |
| `item.started` / `item.completed` · `command_execution` | `item.id, command` (a `powershell.exe -Command …` wrapper, which we strip for display), `aggregated_output, exit_code, status` (`in_progress` / `completed` / `failed`) | `tool_call` / `tool_result` |
| `item.completed` · `file_change` | `item.changes[].{path, kind}`, `status` | `tool_call` + `tool_result` |
| `item.*` · `mcp_tool_call`, `web_search`, `todo_list` | `server, tool, arguments, result, error` / `query` / `items[].{text, completed}` | `tool_call` / `tool_result` / `notice` (both off in our config) |
| `item.completed` · `error` | `item.message` (warnings, e.g. deprecated config) | `notice` |
| `turn.completed` | `usage.{input_tokens, cached_input_tokens, cache_write_input_tokens, output_tokens, reasoning_output_tokens}` | `final` |
| `turn.failed` | `error.message` | `final` (is_error) |
| `error` | `message` | `notice` (is_error) |

Status mapping:
- `timed_out`: our clock ran out.
- `auth_error`: a failure text matching log-in / 401 / 403 / refresh token, or the adapter's pre-run sign-in guards. Never retried.
- `usage_limited`: usage limit / 429 / rate limit / "try again in". Reported, not waited out.
- `infra_error`: any other `turn.failed`/`error`, or no `turn.completed`. Retried at most twice.
- `bad_answer`: a schema was requested and the final message isn't valid JSON matching it.
- `ok`: otherwise.

Codex has no `over_budget` or `out_of_turns`, because there are no such flags. Cost is `None`: the subscription reports tokens, not money.

## How the sign-in reaches the agent, and whether refresh is safe
- **Claude:** the host's own login (`~/.claude/.credentials.json`), read by `claude.exe`. `CLAUDE_CONFIG_DIR` is never set, and `apiKeySource` is `"none"` on every run.
- **Codex:** a **copy** of the host's ChatGPT-login `auth.json` in a per-run `CODEX_HOME`, deleted at run end. The host `auth.json` is only ever read. Refresh is handled by two things:
  1. refusing to run if the host sign-in is more than 7 days old, since Codex refreshes at ~8 and the access token lasts 10;
  2. if a run refreshes its copy anyway, logging a warning (run `codex login` if the host later says logged out) and leaving the host file alone.

  In every run so far the copy's hash was unchanged at the end, so no refresh happened. Deliberately forcing a rotation was **not** tested, because it could log the host out.
- Neither sign-in is ever inside a run folder, a frozen output or a log. The leak scan reads both credential files' token values, never prints them, and finds none in `var/runs` or `var/logs`.

## Differences between the engines, as observed
- **Shell:** Codex runs PowerShell (`powershell.exe -Command …`). Claude uses Git Bash.
  - Codex often writes files with `python -c "Path(...).write_text(...)"` or `Set-Content` rather than its patch tool.
  - Claude can't write through Bash heredocs (they're denied) and uses Write/Edit.
- **Turns:** Codex does each task in **one turn**, with many tool calls inside it. Claude reports 5–8 turns. "Turns" means different things to the two engines, so don't compare them.
- **Speed:** Codex took ~50–72 s for demo-01. Claude sonnet took ~18–27 s.
- **Cost:** Codex reports tokens only. Claude reports an estimated $.
- **Isolation:** Codex is OS-sandboxed (separate user, no network, writes only in the run folder). Claude relies on tool permission rules, so `Bash(python *)` could still reach the network or other folders.
- **Configuration:** Codex's per-run home isolates the user's config completely. Claude still loads the user's plugins (hooks disabled).

## Known gaps
1. **The Claude side has no OS-level isolation on the host** (unchanged from 0a). The Docker executor is the fix.
2. **The Codex sandbox user can't read the user profile.** That is why Codex agents use a separate Python (3.14 in `%TEMP%\vsm-runs\_agent-python`, not the kernel's 3.12). The two engines therefore don't run on identical interpreters yet. The venv is built on first use, which needs network for `pip install pytest`.
3. **Undeletable leftovers.** Folders the Codex sandbox user creates with `tempfile.mkdtemp` get an owner-only ACL that a non-admin can't delete. Codex runs now put TEMP outside `work/` and disable pytest's cache, and cleanup reports such paths instead of crashing. One probe folder from before the fix remains: `%TEMP%\vsm-runs\1d5c330e-…\work\.pytest_cache`. Remove it from an **admin** prompt: `takeown /r /f <path>` then delete.
4. **Codex-side limits:** no budget or turn limits (timeout only), and `codex exec resume` can't change the sandbox (it comes from our `config.toml`, which is rewritten identically).
5. **demo-05..08 have no acceptance tests yet.** Their planned tests are in each `notes.md`; demo-05/06's UI checks need Node in the sandbox. demo-04..06 haven't been run end to end (quota). The kernel's `change.md` follow-up path is still covered only by tests and the adapter-level live resume tests: demo-06 is the first task with a `change.md`, and it wasn't run.
6. **Codex session files** are deleted with the per-run home, so `exec resume` is possible only within a run. Our raw `<run_id>.codex.jsonl` is kept forever.
7. **No CPU cap; SIGINT is best effort on Windows** (unchanged from 0a).
8. **Version headers show uncommitted.** The project has no commits since the initial one, so `commits` in headers show `uncommitted`/`dirty`. Commit to make them meaningful.
