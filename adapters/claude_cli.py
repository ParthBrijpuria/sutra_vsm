"""Claude Code adapter: the ONLY file that builds a `claude` command (hard rule 1).

Event field names come from real streams of Claude Code 2.1.346 saved in
docs/sample_claude_stream.jsonl and docs/sample_claude_worker_stream.jsonl:
  {"type":"system","subtype":"init", model, tools, mcp_servers, permissionMode, session_id, claude_code_version}
  {"type":"system","subtype":"permission_denied", tool_name, tool_use_id, message}
  {"type":"assistant","message":{"content":[{type:text|thinking|tool_use ...}], "usage":{...}}, timestamp}
  {"type":"user","message":{"content":[{type:"tool_result", tool_use_id, content, is_error?}]}, timestamp}
  {"type":"rate_limit_event","rate_limit_info":{status, resetsAt, rateLimitType}}
  {"type":"result", subtype, is_error, result, num_turns, total_cost_usd, usage, session_id,
   structured_output?, api_error_status, terminal_reason, permission_denials, duration_ms}
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from adapters.base import (AgentEvent, Executor, OnEvent, RunResult, RunSpec, Status, clean_env,
                           kill_sequence, read_lines_until, schema_errors)

# Belt-and-braces denials: these are already outside every role's allow-list, but stay
# blocked even if someone widens a role later (no network fetches, no pushing, no pip).
DENY = [
    "Bash(python -m pip *)", "Bash(pip *)", "Bash(pip3 *)", "Bash(curl *)", "Bash(wget *)",
    "Bash(git push *)", "Bash(git remote *)", "Bash(git fetch *)", "Bash(git pull *)",
    "Bash(git clone *)", "Bash(git config *)", "Bash(npm *)", "Bash(npx *)", "Bash(node *npm*)",
    "WebFetch", "WebSearch",
    # node may only run files: no inline code (-e/--eval, -p/--print), no REPL, no stdin script
    *[f"Bash(node {pre}{flag}*)" for flag in ("-e", "--eval", "-p", "--print", "-i", "--interactive",
                                              "--input-type", "- ") for pre in ("", "* ")],
    "Bash(node)", "Bash(node -)",
]
# Hooks off, and Claude's file tools refuse any path outside the working folder (Claude Code
# >= 2.1.314, docs: permissions -> "Block file-tool reads and writes outside the working
# directories"). This doesn't limit Bash; see docs/stage1_plan.md (gap #5).
SETTINGS = {"disableAllHooks": True,
            "permissions": {"blockReadsOutsideWorkingDirectories": True,
                            "blockWritesOutsideWorkingDirectories": True}}
SETTINGS_JSON = json.dumps(SETTINGS, separators=(",", ":"))
# Bare file-tool names in a role's tool list are never *allowed* as-is (a bare "Read" would
# allow reading anywhere). Reads, Glob and Grep inside the working folder need no rule in
# dontAsk mode; edits get a rule scoped to the working folder ("./**" = relative to cwd;
# an Edit rule covers Write and NotebookEdit too).
SCOPED_ALLOW = {"Read": None, "Glob": None, "Grep": None, "Edit": "Edit(./**)", "Write": "Edit(./**)"}
MAX_CMDLINE = 30000  # CreateProcess allows 32767; leave headroom

_AUTH_RE = re.compile(r"not logged in|/login|invalid api key|authentication[_ ]error|oauth token|"
                      r"token (has )?expired|unauthori[sz]ed|\b401\b|\b403\b|invalid.*credential", re.I)
_LIMIT_RE = re.compile(r"usage limit|rate[_ ]limit|limit reached|\b429\b|quota|hit your limit|"
                       r"out of (extra )?usage", re.I)


def resolve_binary() -> str:
    """Find the real claude executable (never the claude.cmd shim: 8K cmdline limit)."""
    explicit = os.environ.get("VSM_CLAUDE_BIN")
    if explicit:
        return explicit
    found = shutil.which("claude")
    if not found:
        raise FileNotFoundError("claude not found on PATH (set VSM_CLAUDE_BIN)")
    p = Path(found)
    if os.name == "nt" and p.suffix.lower() != ".exe":
        exe = p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if exe.exists():
            return str(exe)
        raise FileNotFoundError(f"{p} is a shim and no claude.exe was found next to it (set VSM_CLAUDE_BIN)")
    return str(p)


def rule_path(path: str) -> str:
    """An absolute path as a permission-rule path: '//c/Users/x' on Windows (the docs: paths
    are normalised to POSIX form, 'C:\\Users' becomes '/c/Users'; '//' = filesystem root)."""
    p = Path(path).resolve().as_posix()  # C:/Users/x
    if len(p) > 1 and p[1] == ":":
        p = "/" + p[0].lower() + p[2:]
    return "/" + p.rstrip("/")


def allow_rules(allowed: list[str]) -> list[str]:
    out = [SCOPED_ALLOW.get(t, t) for t in allowed]
    return list(dict.fromkeys(r for r in out if r))


def deny_rules(deny_read: list[str]) -> list[str]:
    rules = []
    for d in deny_read:
        rp = rule_path(d)
        rules += [f"Read({rp}/**)", f"Edit({rp}/**)"]
    # The agent's own git repo: its config and hooks would let `git commit` run any command.
    return rules + ["Edit(./.git/**)"]


def tool_names(allowed: list[str]) -> list[str]:
    """'Bash(git *)' -> 'Bash'; keeps order, drops duplicates. Path-scoped Edit rules
    (Stage 2 task workers: 'Edit(./pkg/a.py)') also need the Write tool to exist, to create
    those files; the Edit rule is what permits it."""
    names = list(dict.fromkeys(t.split("(", 1)[0] for t in allowed))
    if any(t.startswith("Edit(") for t in allowed) and "Write" not in names:
        names.append("Write")
    return names


class ClaudeEngine:
    name = "claude"

    def __init__(self, log_dir: Path, binary: str | None = None, kill_grace_s: float = 5.0):
        self.log_dir = Path(log_dir)
        self._binary = binary
        self.kill_grace_s = kill_grace_s

    @property
    def binary(self) -> str:
        if self._binary is None:
            self._binary = resolve_binary()
        return self._binary

    # -- command ------------------------------------------------------------
    def build_command(self, spec: RunSpec) -> tuple[list[str], dict[str, str], str]:
        """Return (argv, env, stdin_text). The prompt travels on stdin, not argv."""
        allowed = spec.tools or ["Read", "Glob", "Grep"]
        argv = [
            self.binary, "-p",
            "--output-format", "stream-json", "--verbose",
            "--setting-sources", "user",
            "--settings", SETTINGS_JSON,
            "--strict-mcp-config",  # no MCP servers at all (and see ENABLE_CLAUDEAI_MCP_SERVERS)
            "--permission-mode", "dontAsk",
            "--tools", ",".join(tool_names(allowed)),
        ]
        allow = allow_rules(allowed)
        if allow:
            argv += ["--allowedTools", *allow]
        argv += ["--disallowedTools", *DENY, *deny_rules(spec.deny_read)]
        if spec.model:
            argv += ["--model", spec.model]
        if spec.max_budget_usd is not None:
            argv += ["--max-budget-usd", str(spec.max_budget_usd)]
        if spec.max_turns is not None:
            argv += ["--max-turns", str(spec.max_turns)]
        if spec.role_prompt:
            argv += ["--append-system-prompt", spec.role_prompt]
        if spec.json_schema is not None:
            argv += ["--json-schema", json.dumps(spec.json_schema, separators=(",", ":"))]
        if spec.resume_session:
            argv += ["--resume", spec.resume_session]
        else:
            argv += ["--session-id", spec.call_id or spec.run_id]

        if os.name == "nt" and len(subprocess.list2cmdline(argv)) > MAX_CMDLINE:
            raise ValueError("claude command line too long; move role prompt/schema to a file")

        env = {
            # Subscription login comes from the user's ~/.claude (CLAUDE_CONFIG_DIR deliberately unset).
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",  # account connectors (Gmail, Slack...) stay off
        }
        if os.name == "nt":
            bash = _git_bash()
            if bash:
                env["CLAUDE_CODE_GIT_BASH_PATH"] = bash
        return argv, clean_env(env), spec.prompt

    def permission_summary(self, spec: RunSpec) -> dict:
        allowed = spec.tools or ["Read", "Glob", "Grep"]
        return {"mode": "dontAsk", "tools": tool_names(allowed), "allowed": allow_rules(allowed),
                "denied": DENY + deny_rules(spec.deny_read),
                "file_tools": "working folder only (blockReads/WritesOutsideWorkingDirectories)",
                "setting_sources": "user", "hooks": "disabled", "mcp": "none (strict)",
                "skip_permissions": False, "config_dir": "user default (~/.claude)"}

    def version(self, executor: Executor, cwd: str) -> str | None:
        try:
            proc = executor.start([self.binary, "--version"], {"DISABLE_AUTOUPDATER": "1"}, cwd)
            out = " ".join(proc.lines()).strip()
            proc.wait(30)
            return out or None
        except OSError:
            return None

    # -- run ----------------------------------------------------------------
    def log_path(self, run_id: str, call_id: str | None = None) -> Path:
        if call_id:  # Stage 1: one raw file per call
            return self.log_dir / run_id / f"{call_id}.claude.jsonl"
        return self.log_dir / f"{run_id}.claude.jsonl"

    def run(self, spec: RunSpec, executor: Executor, on_event: OnEvent | None = None) -> RunResult:
        emit = on_event or (lambda _e: None)
        log_path = self.log_path(spec.run_id, spec.call_id)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        base = {"run_id": spec.run_id, "engine": self.name, "log_path": str(log_path)}

        try:
            argv, env, stdin_text = self.build_command(spec)
            proc = executor.start(argv, env, spec.workdir, stdin_text)
        except (OSError, ValueError) as e:
            return RunResult(**base, status=Status.infra_error, detail=f"could not start claude: {e}")

        init: dict | None = None
        final: dict | None = None
        rate_rejected: dict | None = None
        timed_out = False
        # Append: a resume in the same run continues the same raw file (rule 5: never rewritten).
        with open(log_path, "a", encoding="utf-8", newline="\n") as raw:
            for line in read_lines_until(proc, started + spec.timeout_s):
                if line is None:
                    timed_out = True
                    break
                raw.write(line + "\n")
                raw.flush()  # so `vsm show --raw` and crash forensics see it immediately
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    emit(AgentEvent(type="notice", summary=f"non-JSON output: {line[:120]}"))
                    continue
                if obj.get("type") == "system" and obj.get("subtype") == "init":
                    init = obj
                elif obj.get("type") == "result":
                    final = obj
                elif obj.get("type") == "rate_limit_event" and (obj.get("rate_limit_info") or {}).get("status") == "rejected":
                    rate_rejected = obj["rate_limit_info"]
                for ev in translate(obj):
                    emit(ev)

        if timed_out:
            gone = kill_sequence(proc, self.kill_grace_s)
            exit_code = None
        else:
            exit_code = proc.wait(30)
            gone = kill_sequence(proc, self.kill_grace_s)  # no-op unless something lingers
        status, detail = classify(final, timed_out=timed_out, stderr=proc.stderr_tail(),
                                  exit_code=exit_code, schema=spec.json_schema, rate_rejected=rate_rejected)
        if not gone:
            detail = (detail or "") + " | WARNING: processes still alive after kill sequence"

        usage = (final or {}).get("usage") or {}
        return RunResult(
            **base, status=status, detail=detail,
            result_text=(final or {}).get("result"),
            structured=(final or {}).get("structured_output") if status == Status.ok else None,
            cost_usd=(final or {}).get("total_cost_usd"),
            tokens={k: usage.get(k) for k in ("input_tokens", "output_tokens",
                                               "cache_read_input_tokens", "cache_creation_input_tokens")} if usage else None,
            session_id=(final or init or {}).get("session_id"),
            model=(init or {}).get("model"),
            turns=(final or {}).get("num_turns"),
            duration_s=round(time.monotonic() - started, 2),
        )


def _git_bash() -> str | None:
    git = shutil.which("git")
    if not git:
        return None
    root = Path(git).resolve().parent.parent  # ...\Git\cmd\git.exe -> ...\Git
    bash = root / "bin" / "bash.exe"
    return str(bash) if bash.exists() else None


def classify(final: dict | None, *, timed_out: bool, stderr: str, exit_code: int | None,
             schema: dict | None, rate_rejected: dict | None = None) -> tuple[Status, str | None]:
    if timed_out:
        return Status.timed_out, "our wall-clock limit was reached"
    if final is None:
        text = stderr.strip()
        if _AUTH_RE.search(text):
            return Status.auth_error, text[-500:]
        if rate_rejected or _LIMIT_RE.search(text):
            return Status.usage_limited, text[-500:] or json.dumps(rate_rejected)
        return Status.infra_error, f"no result event (exit {exit_code}): {text[-500:]}"

    subtype = final.get("subtype") or ""
    if subtype == "error_max_turns":
        return Status.out_of_turns, subtype
    if "budget" in subtype:
        return Status.over_budget, subtype
    if final.get("is_error") or subtype != "success":
        text = f"{final.get('result') or ''} {final.get('errors') or ''} {stderr}"
        api = final.get("api_error_status")
        if api in (401, 403) or _AUTH_RE.search(text):
            return Status.auth_error, text.strip()[-500:]
        if api == 429 or rate_rejected or _LIMIT_RE.search(text):
            return Status.usage_limited, text.strip()[-500:]
        return Status.infra_error, f"{subtype}: {text.strip()[-500:]}"
    if schema is not None:
        structured = final.get("structured_output")
        if not isinstance(structured, dict):
            return Status.bad_answer, "schema requested but no structured_output"
        errs = schema_errors(schema, structured)
        if errs:
            return Status.bad_answer, "; ".join(errs)[:500]
    return Status.ok, None


# ---------------------------------------------------------------------------
# Raw Claude line -> common AgentEvents
# ---------------------------------------------------------------------------

def _short(text: Any, n: int = 100) -> str:
    s = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _tool_summary(name: str, inp: dict) -> str:
    if name in ("Read", "Write", "Edit", "NotebookEdit"):
        p = str(inp.get("file_path", ""))
        return f"{name} {Path(p).name if p else ''}".strip()
    if name == "Bash":
        return f"Bash $ {_short(inp.get('command', ''), 90)}"
    if name in ("Grep", "Glob"):
        return f"{name} {_short(inp.get('pattern', ''), 60)}"
    return f"{name} {_short(inp, 80)}"


def _result_text(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return content if isinstance(content, str) else json.dumps(content)


def translate(obj: dict) -> list[AgentEvent]:
    t = obj.get("type")
    ts = obj.get("timestamp") or obj.get("written_at")
    if t == "system":
        st = obj.get("subtype")
        if st == "init":
            return [AgentEvent(type="session_started", time=ts,
                               summary=f"{obj.get('model')} · {len(obj.get('tools') or [])} tools · {obj.get('permissionMode')}",
                               data={k: obj.get(k) for k in ("session_id", "model", "tools", "permissionMode",
                                                              "claude_code_version", "apiKeySource", "cwd")}
                               | {"mcp_servers": [m.get("name") for m in obj.get("mcp_servers") or []]})]
        if st == "permission_denied":
            return [AgentEvent(type="permission_denied", time=ts, summary=f"denied {obj.get('tool_name')}",
                               data={"tool": obj.get("tool_name"), "call_id": obj.get("tool_use_id"),
                                     "message": obj.get("message")})]
        return [AgentEvent(type="notice", time=ts, summary=f"system/{st}", data={"subtype": st})]
    if t == "assistant":
        out = []
        for block in (obj.get("message") or {}).get("content") or []:
            bt = block.get("type")
            if bt == "text":
                out.append(AgentEvent(type="message", time=ts, summary=_short(block.get("text", "")),
                                      data={"text": block.get("text", "")}))
            elif bt == "thinking":
                out.append(AgentEvent(type="thinking", time=ts, summary=_short(block.get("thinking", "")),
                                      data={"text": block.get("thinking", "")}))
            elif bt == "tool_use":
                inp = block.get("input") or {}
                out.append(AgentEvent(type="tool_call", time=ts, summary=_tool_summary(block.get("name", "?"), inp),
                                      data={"tool": block.get("name"), "call_id": block.get("id"), "input": inp}))
        return out
    if t == "user":
        out = []
        content = (obj.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_result":
                text = _result_text(block.get("content"))
                err = bool(block.get("is_error"))
                out.append(AgentEvent(type="tool_result", time=ts,
                                      summary=("ERROR " if err else "") + _short(text, 90),
                                      data={"call_id": block.get("tool_use_id"), "is_error": err, "output": text}))
        return out
    if t == "rate_limit_event":
        info = obj.get("rate_limit_info") or {}
        return [AgentEvent(type="limit_info", time=ts, summary=f"{info.get('rateLimitType')}: {info.get('status')}",
                           data=info)]
    if t == "result":
        usage = obj.get("usage") or {}
        return [AgentEvent(type="final", time=ts,
                           summary=f"{obj.get('subtype')} · {obj.get('num_turns')} turns · ${obj.get('total_cost_usd') or 0:.4f}",
                           data={k: obj.get(k) for k in ("subtype", "is_error", "result", "num_turns", "total_cost_usd",
                                                          "duration_ms", "session_id", "structured_output",
                                                          "api_error_status", "terminal_reason", "permission_denials")}
                           | {"usage": {k: usage.get(k) for k in ("input_tokens", "output_tokens",
                                                                    "cache_read_input_tokens", "cache_creation_input_tokens")}})]
    return [AgentEvent(type="other", time=ts, summary=str(t), data={"raw_type": t})]
