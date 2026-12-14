"""Codex CLI adapter: the ONLY file that builds a `codex` command (hard rule 1).

Event field names come from real `codex exec --json` streams of codex-cli 0.177.4, saved in
docs/sample_codex_stream.jsonl (and the other docs/sample_codex_*.jsonl files):
  {"type":"thread.started","thread_id"}            <- the session id used by `exec resume`
  {"type":"turn.started"}
  {"type":"item.started"|"item.updated"|"item.completed","item":{"id","type",...}}
      item.type: agent_message{text, phase: commentary|final_answer}, reasoning{text},
                 command_execution{command, aggregated_output, exit_code, status},
                 file_change{changes:[{path, kind}], status}, mcp_tool_call{server, tool, ...},
                 web_search{query}, todo_list{items}, error{message}
  {"type":"turn.completed","usage":{input_tokens, cached_input_tokens, cache_write_input_tokens,
                                    output_tokens, reasoning_output_tokens}}
  {"type":"turn.failed","error":{"message"}}     {"type":"error","message"}

Sign-in (docs/codex_auth.md): every run gets its own CODEX_HOME under var/codex-home/<run_id>
holding a copy of the host's ChatGPT-login auth.json plus a config.toml we write. Host config,
AGENTS.md, plugins, MCP servers, memories and hooks are therefore never loaded. The host's
auth.json is only ever READ: if a run refreshes its copy, we log a warning and never write back.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from adapters.base import (AgentEvent, Executor, OnEvent, RunResult, RunSpec, Status, clean_env,
                           kill_sequence, read_lines_until, schema_errors)

# Our config for the per-run CODEX_HOME. The host's ~/.codex/config.toml is never read.
CONFIG_TOML = """\
# Written by vsm (adapters/codex_cli.py) for one run. Do not edit.
approval_policy = "never"          # exec can't ask anyone; out-of-sandbox actions just fail
sandbox_mode = "workspace-write"   # write only inside the run folder (cwd)
web_search = "disabled"
check_for_update_on_startup = false

[sandbox_workspace_write]
network_access = false
exclude_tmpdir_env_var = true      # run folders live under %TEMP%: don't make all of TEMP writable
exclude_slash_tmp = true
writable_roots = [{agent_tmp}]  # the agent's own TEMP, next to the run folder

[windows]
sandbox = "elevated"               # without this the Windows sandbox is off and the workspace is read-only

[features]
apps = false
plugins = false
remote_plugin = false
memories = false
browser_use = false
browser_use_external = false
in_app_browser = false
computer_use = false
image_generation = false
hooks = false
goals = false

[agents]
enabled = false
"""

# Refuse to start when the host sign-in is this old: Codex itself refreshes at ~8 days, and a
# refresh inside a copy is the one thing that could rotate the host's refresh token.
MAX_AUTH_AGE_DAYS = 7.0
MAX_CMDLINE = 30000

_AUTH_RE = re.compile(r"not logged in|log ?in again|codex login|unauthori[sz]ed|\b401\b|\b403\b|"
                      r"refresh[_ ]token|token (has )?expired|invalid.*(token|credential)|auth(entication)? (failed|error)",
                      re.I)
_LIMIT_RE = re.compile(r"usage limit|rate[_ ]limit|limit reached|\b429\b|quota|hit your limit|"
                       r"too many requests|try again (at|in)", re.I)


def config_toml(agent_tmp: Path) -> str:
    return CONFIG_TOML.replace("{agent_tmp}", "'" + str(agent_tmp) + "'")  # TOML literal string


def host_codex_home() -> Path:
    env = os.environ.get("CODEX_HOME")
    return Path(env) if env else Path.home() / ".codex"


def resolve_binary() -> str:
    """Find the real codex.exe (a .cmd/.ps1 shim would hit the 8K cmdline limit and lose stdin)."""
    explicit = os.environ.get("VSM_CODEX_BIN")
    if explicit:
        return explicit
    found = shutil.which("codex")
    if not found:
        raise FileNotFoundError("codex not found on PATH (set VSM_CODEX_BIN)")
    p = Path(found)
    if os.name == "nt" and p.suffix.lower() != ".exe":
        exe = p.with_suffix(".exe")
        if exe.exists():
            return str(exe)
        raise FileNotFoundError(f"{p} is a shim and no codex.exe was found next to it (set VSM_CODEX_BIN)")
    return str(p)


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


class AuthProblem(Exception):
    pass


def check_host_auth(host_home: Path, now: datetime | None = None) -> dict:
    """Return non-secret facts about the host sign-in, or raise AuthProblem. Never returns tokens."""
    path = host_home / "auth.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise AuthProblem(f"no Codex sign-in at {path}: run `codex login` on this machine") from None
    except (OSError, ValueError) as e:
        raise AuthProblem(f"can't read {path}: {e}") from None
    if data.get("OPENAI_API_KEY"):
        raise AuthProblem("auth.json holds an API key; Stage 0 uses the ChatGPT subscription login only")
    if data.get("auth_mode") != "chatgpt" or not (data.get("tokens") or {}).get("refresh_token"):
        raise AuthProblem(f"auth.json is not a ChatGPT login (auth_mode={data.get('auth_mode')!r}): run `codex login`")
    last = data.get("last_refresh")
    try:
        last_dt = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        raise AuthProblem(f"auth.json has no readable last_refresh ({last!r})") from None
    age_days = ((now or datetime.now(timezone.utc)) - last_dt).total_seconds() / 86400
    if age_days > MAX_AUTH_AGE_DAYS:
        raise AuthProblem(f"host Codex sign-in was last refreshed {age_days:.1f} days ago (limit {MAX_AUTH_AGE_DAYS:g}); "
                          "open Codex or run any `codex` command on this machine once so it refreshes, then retry")
    return {"auth_mode": "chatgpt", "last_refresh": last, "age_days": round(age_days, 2)}


class CodexEngine:
    name = "codex"

    def __init__(self, log_dir: Path, home_root: Path | None = None, binary: str | None = None,
                 host_home: Path | None = None, kill_grace_s: float = 5.0, path_prepend: list[str] | None = None):
        self.log_dir = Path(log_dir)
        self.home_root = Path(home_root) if home_root else self.log_dir.parent / "codex-home"
        self.host_home = Path(host_home) if host_home else host_codex_home()
        self._binary = binary
        self.kill_grace_s = kill_grace_s
        # Codex runs commands as a separate sandbox user, so tools must live where that user may
        # execute them (the kernel passes sandbox.manager.agent_python_scripts()).
        self.path_prepend = [p for p in (path_prepend or []) if p]
        self._seed: dict[str, str | None] = {}  # run_id -> sha of the auth.json we copied in
        self._warned: set[str] = set()  # runs already warned about a refreshed copy

    @property
    def binary(self) -> str:
        if self._binary is None:
            self._binary = resolve_binary()
        return self._binary

    # -- per-run CODEX_HOME ---------------------------------------------------
    def home(self, run_id: str) -> Path:
        return self.home_root / run_id

    def agent_tmp(self, workdir: str) -> Path:
        return Path(workdir).parent / "agent-tmp"

    def prepare_home(self, run_id: str, workdir: str) -> Path:
        """Create the run's CODEX_HOME once per run (a resume reuses it: sessions live there)."""
        home = self.home(run_id)
        tmp = self.agent_tmp(workdir)
        tmp.mkdir(parents=True, exist_ok=True)
        if not (home / "auth.json").exists():
            check_host_auth(self.host_home)
            home.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.host_home / "auth.json", home / "auth.json")
            self._seed[run_id] = _sha(home / "auth.json")
        (home / "config.toml").write_text(config_toml(tmp), encoding="utf-8")
        return home

    def check_refresh(self, run_id: str) -> str | None:
        """Detect whether Codex refreshed the run's copy of the sign-in. Returns a warning (once) or None.

        The host's ~/.codex/auth.json is NEVER written. If the copy was refreshed, its refresh token
        may have rotated the host's out; we only warn, and the owner decides what to do.
        """
        seed = self._seed.get(run_id)
        now_sha = _sha(self.home(run_id) / "auth.json")
        if seed is None or now_sha is None or now_sha == seed or run_id in self._warned:
            return None
        self._warned.add(run_id)
        return ("WARNING: Codex refreshed this run's copy of the sign-in. The host ~/.codex/auth.json was left "
                "untouched. If Codex on this machine later says you're logged out, run `codex login`.")

    def cleanup(self, run_id: str) -> str | None:
        """End of run: last refresh check, then delete the run's CODEX_HOME (it holds a credential copy)."""
        note = self.check_refresh(run_id)
        shutil.rmtree(self.home(run_id), ignore_errors=True)
        self._seed.pop(run_id, None)
        self._warned.discard(run_id)
        return note

    # -- command ------------------------------------------------------------
    def build_command(self, spec: RunSpec, home: Path) -> tuple[list[str], dict[str, str], str]:
        """Return (argv, env, stdin_text). The prompt travels on stdin ('-'), not argv."""
        argv = [self.binary, "exec"]
        if spec.resume_session:
            argv.append("resume")
        argv += ["--json", "-o", str(home / "last_message.txt")]
        if spec.json_schema is not None:
            schema_file = home / "output_schema.json"
            schema_file.write_text(json.dumps(spec.json_schema), encoding="utf-8")
            argv += ["--output-schema", str(schema_file)]
        if spec.model:
            argv += ["-m", spec.model]
        if spec.resume_session:
            argv.append(spec.resume_session)  # exec resume has no --sandbox/-C: cwd + our config.toml decide
        else:
            argv += ["--sandbox", "workspace-write", "-C", spec.workdir]
        argv.append("-")

        if os.name == "nt" and len(subprocess.list2cmdline(argv)) > MAX_CMDLINE:
            raise ValueError("codex command line too long")

        # No system-prompt flag: the role prompt goes at the top of the prompt (follow-ups don't repeat it).
        text = spec.prompt
        if spec.role_prompt and not spec.resume_session:
            text = f"{spec.role_prompt.strip()}\n\n---\n\n{spec.prompt}"
        env = {"CODEX_HOME": str(home), "NO_COLOR": "1",
               # git/python look for config under HOME; the profile is unreadable to the sandbox user
               "HOME": str(Path(spec.workdir).parent),
               # Inside the sandbox only the run folder is writable, so TEMP must be the agent's own.
               "TEMP": str(self.agent_tmp(spec.workdir)), "TMP": str(self.agent_tmp(spec.workdir)),
               # pytest's cache dir gets an owner-only ACL we couldn't read or delete afterwards
               "PYTEST_ADDOPTS": "-p no:cacheprovider"}
        if self.path_prepend:
            from sandbox.manager import tool_path_dirs
            env["PATH"] = os.pathsep.join(dict.fromkeys([*self.path_prepend, *tool_path_dirs()]))
        return argv, clean_env(env), text

    def permission_summary(self, spec: RunSpec) -> dict:
        return {"sandbox": "workspace-write (Windows elevated sandbox)", "approval_policy": "never",
                "network": "off", "writable": "run folder only (TEMP excluded)", "web_search": "disabled",
                "codex_home": "per run (var/codex-home/<run_id>), host config not loaded",
                "features_off": ["apps", "plugins", "memories", "browser_use", "computer_use", "hooks", "agents"],
                "bypass_sandbox": False, "trust": False,
                "budget_and_turns": "not supported by codex exec; our wall-clock timeout only"}

    def version(self, executor: Executor, cwd: str) -> str | None:
        try:
            proc = executor.start([self.binary, "--version"], {"NO_COLOR": "1"}, cwd)
            out = " ".join(proc.lines()).strip()
            proc.wait(30)
            return out or None
        except OSError:
            return None

    # -- run ----------------------------------------------------------------
    def log_path(self, run_id: str, call_id: str | None = None) -> Path:
        if call_id:  # Stage 1: one raw file per call
            return self.log_dir / run_id / f"{call_id}.codex.jsonl"
        return self.log_dir / f"{run_id}.codex.jsonl"

    def run(self, spec: RunSpec, executor: Executor, on_event: OnEvent | None = None) -> RunResult:
        emit = on_event or (lambda _e: None)
        log_path = self.log_path(spec.run_id, spec.call_id)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        base = {"run_id": spec.run_id, "engine": self.name, "log_path": str(log_path)}

        try:
            home = self.prepare_home(spec.run_id, spec.workdir)
        except AuthProblem as e:
            return RunResult(**base, status=Status.auth_error, detail=str(e))
        except OSError as e:
            return RunResult(**base, status=Status.infra_error, detail=f"could not prepare CODEX_HOME: {e}")
        try:
            argv, env, stdin_text = self.build_command(spec, home)
            proc = executor.start(argv, env, spec.workdir, stdin_text)
        except (OSError, ValueError) as e:
            return RunResult(**base, status=Status.infra_error, detail=f"could not start codex: {e}")

        thread_id: str | None = spec.resume_session
        usage_total: dict[str, int] = {}
        turns = 0
        last_message: str | None = None
        failures: list[str] = []
        timed_out = False
        with open(log_path, "a", encoding="utf-8", newline="\n") as raw:
            for line in read_lines_until(proc, started + spec.timeout_s):
                if line is None:
                    timed_out = True
                    break
                raw.write(line + "\n")
                raw.flush()
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    emit(AgentEvent(type="notice", summary=f"non-JSON output: {line[:120]}"))
                    continue
                t = obj.get("type")
                if t == "thread.started":
                    thread_id = obj.get("thread_id") or thread_id
                elif t == "turn.completed":
                    turns += 1
                    for k, v in (obj.get("usage") or {}).items():
                        if isinstance(v, int):
                            usage_total[k] = usage_total.get(k, 0) + v
                elif t == "turn.failed":
                    failures.append(str((obj.get("error") or {}).get("message") or "turn failed"))
                elif t == "error":
                    failures.append(str(obj.get("message") or "error"))
                elif t == "item.completed":
                    item = obj.get("item") or {}
                    if item.get("type") == "agent_message":
                        last_message = item.get("text")
                for ev in translate(obj):
                    emit(ev)

        if timed_out:
            gone = kill_sequence(proc, self.kill_grace_s)
            exit_code = None
        else:
            exit_code = proc.wait(30)
            gone = kill_sequence(proc, self.kill_grace_s)

        note = self.check_refresh(spec.run_id)
        if note:
            emit(AgentEvent(type="notice", summary=note[:100], data={"auth_refresh": note, "is_error": True}))

        file_msg = _read_text(home / "last_message.txt")
        result_text = file_msg if file_msg is not None else last_message
        status, detail, structured = classify(completed=turns > 0, failures=failures, timed_out=timed_out,
                                              stderr=proc.stderr_tail(), exit_code=exit_code,
                                              schema=spec.json_schema, result_text=result_text)
        if not gone:
            detail = (detail or "") + " | WARNING: processes still alive after kill sequence"

        return RunResult(
            **base, status=status, detail=detail, result_text=result_text, structured=structured,
            cost_usd=None,  # subscription: codex reports tokens, not money
            tokens={"input_tokens": usage_total.get("input_tokens"),
                    "output_tokens": usage_total.get("output_tokens"),
                    "cache_read_input_tokens": usage_total.get("cached_input_tokens"),
                    "reasoning_output_tokens": usage_total.get("reasoning_output_tokens")} if usage_total else None,
            session_id=thread_id, model=spec.model or session_model(home, thread_id),
            turns=turns or None, duration_s=round(time.monotonic() - started, 2),
        )


def _read_text(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8")
        return text if text.strip() else None
    except OSError:
        return None


def session_model(home: Path, thread_id: str | None) -> str | None:
    """The stream doesn't name the model; the session file's turn_context does."""
    if not thread_id:
        return None
    for f in sorted((home / "sessions").rglob(f"*{thread_id}*.jsonl")):
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if '"turn_context"' in line:
                    model = (json.loads(line).get("payload") or {}).get("model")
                    if model:
                        return model
        except (OSError, ValueError):
            continue
    return None


def classify(*, completed: bool, failures: list[str], timed_out: bool, stderr: str, exit_code: int | None,
             schema: dict | None, result_text: str | None) -> tuple[Status, str | None, Any]:
    if timed_out:
        return Status.timed_out, "our wall-clock limit was reached", None
    if failures or not completed:
        text = " | ".join(failures) + " " + stderr.strip()
        if _AUTH_RE.search(text):
            return Status.auth_error, text.strip()[-500:], None
        if _LIMIT_RE.search(text):
            return Status.usage_limited, text.strip()[-500:], None
        why = "turn failed" if failures else f"no turn.completed (exit {exit_code})"
        return Status.infra_error, f"{why}: {text.strip()[-500:]}", None
    if schema is not None:
        try:
            structured = json.loads(result_text or "")
        except ValueError:
            return Status.bad_answer, "schema requested but the final message is not JSON", None
        errs = schema_errors(schema, structured)
        if errs:
            return Status.bad_answer, "; ".join(errs)[:500], None
        return Status.ok, None, structured
    return Status.ok, None, None


# ---------------------------------------------------------------------------
# Raw Codex line -> common AgentEvents
# ---------------------------------------------------------------------------

def _short(text: Any, n: int = 100) -> str:
    s = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


_PS_RE = re.compile(r"""^"?[^"]*powershell(\.exe)?"?\s+(?:-\w+\s+)*?-Command\s+(.*)$""", re.I | re.S)


def _command_text(cmd: Any) -> str:
    """Show the command the model wrote, not the powershell.exe wrapper around it."""
    s = cmd if isinstance(cmd, str) else " ".join(map(str, cmd or []))
    m = _PS_RE.match(s)
    if m:
        s = m.group(2).strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
            s = s[1:-1]
    return s


def translate(obj: dict) -> list[AgentEvent]:
    t = obj.get("type")
    if t == "thread.started":
        return [AgentEvent(type="session_started", summary=f"thread {obj.get('thread_id')}",
                           data={"session_id": obj.get("thread_id")})]
    if t == "turn.started":
        return [AgentEvent(type="notice", summary="turn started", data={"raw_type": t})]
    if t == "turn.completed":
        u = obj.get("usage") or {}
        return [AgentEvent(type="final", summary=f"turn completed · in {u.get('input_tokens')} "
                                                 f"(cached {u.get('cached_input_tokens')}) · out {u.get('output_tokens')}",
                           data={"usage": u})]
    if t == "turn.failed":
        msg = (obj.get("error") or {}).get("message")
        return [AgentEvent(type="final", summary=f"turn failed: {_short(msg, 90)}",
                           data={"is_error": True, "error": msg})]
    if t == "error":
        return [AgentEvent(type="notice", summary=f"error: {_short(obj.get('message'), 90)}",
                           data={"is_error": True, "message": obj.get("message")})]
    if t in ("item.started", "item.updated", "item.completed"):
        return _item_events(t, obj.get("item") or {})
    return [AgentEvent(type="other", summary=str(t), data={"raw_type": t})]


def _item_events(t: str, item: dict) -> list[AgentEvent]:
    it = item.get("type")
    iid = item.get("id")
    done = t == "item.completed"
    if it == "agent_message":
        if not done:
            return []
        text = item.get("text") or ""
        return [AgentEvent(type="message", summary=_short(text), data={"text": text, "phase": item.get("phase")})]
    if it == "reasoning":
        if not done:
            return []
        text = item.get("text") or ""
        return [AgentEvent(type="thinking", summary=_short(text), data={"text": text})]
    if it == "command_execution":
        cmd = _command_text(item.get("command"))
        if t == "item.started":
            return [AgentEvent(type="tool_call", summary=f"Shell $ {_short(cmd, 90)}",
                               data={"tool": "shell", "call_id": iid, "input": {"command": item.get("command")}})]
        if not done:
            return []
        code = item.get("exit_code")
        err = item.get("status") != "completed" or (code not in (0, None))
        out = item.get("aggregated_output") or ""
        head = f"exit {code}" if code is not None else str(item.get("status"))
        return [AgentEvent(type="tool_result", summary=("ERROR " if err else "") + f"{head} {_short(out, 80)}".strip(),
                           data={"call_id": iid, "is_error": err, "output": out, "exit_code": code,
                                 "status": item.get("status")})]
    if it == "file_change":
        if not done:
            return []
        changes = item.get("changes") or []
        names = ", ".join(f"{c.get('kind', '?')} {Path(str(c.get('path', ''))).name}" for c in changes)
        err = item.get("status") not in (None, "completed")
        return [AgentEvent(type="tool_call", summary=f"Patch {_short(names, 90)}",
                           data={"tool": "apply_patch", "call_id": iid, "input": {"changes": changes}}),
                AgentEvent(type="tool_result", summary=("ERROR " if err else "") + str(item.get("status")),
                           data={"call_id": iid, "is_error": err, "output": str(item.get("status"))})]
    if it == "mcp_tool_call":
        name = f"{item.get('server')}.{item.get('tool')}"
        if t == "item.started":
            return [AgentEvent(type="tool_call", summary=f"MCP {name}",
                               data={"tool": name, "call_id": iid, "input": item.get("arguments")})]
        if not done:
            return []
        err = bool(item.get("error")) or item.get("status") == "failed"
        out = item.get("error") or item.get("result")
        return [AgentEvent(type="tool_result", summary=("ERROR " if err else "") + _short(out, 90),
                           data={"call_id": iid, "is_error": err, "output": out})]
    if it == "web_search":
        if not done:
            return []
        return [AgentEvent(type="tool_call", summary=f"WebSearch {_short(item.get('query'), 80)}",
                           data={"tool": "web_search", "call_id": iid, "input": {"query": item.get("query")}})]
    if it == "todo_list":
        if t == "item.started" or not item.get("items"):
            return []
        items = item.get("items") or []
        done_n = sum(1 for x in items if x.get("completed"))
        return [AgentEvent(type="notice", summary=f"plan {done_n}/{len(items)} done", data={"todo": items})]
    if it == "error":
        return [AgentEvent(type="notice", summary=f"error: {_short(item.get('message'), 90)}",
                           data={"is_error": True, "message": item.get("message")})]
    if not done:
        return []
    return [AgentEvent(type="other", summary=f"item/{it}", data={"raw_type": f"item/{it}", "item": item})]
