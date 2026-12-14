"""The shared interface between the kernel, the engine adapters and the sandbox.

Layering (see docs/stage0_plan.md):
    kernel  --RunSpec-->  Engine adapter  --argv/env/stdin-->  Executor (sandbox)
An adapter *builds* commands; only an Executor *starts* processes. That split is
what lets a DockerExecutor replace the LocalExecutor later without touching adapters.
"""

from __future__ import annotations

import queue
import threading
import time
from enum import Enum
from typing import Any, Callable, Iterator, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

# Env vars that would silently switch an engine from the subscription to API billing.
# Every adapter strips these, and the Executor strips them again (defence in depth).
FORBIDDEN_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY")


class Status(str, Enum):
    ok = "ok"
    bad_answer = "bad_answer"
    over_budget = "over_budget"
    out_of_turns = "out_of_turns"
    timed_out = "timed_out"
    usage_limited = "usage_limited"
    auth_error = "auth_error"
    infra_error = "infra_error"


# Rule 9: only failures that are not the agent's fault are retried.
RETRYABLE = {Status.infra_error: 2, Status.usage_limited: 1}


class RunSpec(BaseModel):
    run_id: str  # UUID; also the Claude session ID for the first invocation
    engine: Literal["claude", "codex"]
    prompt: str
    role_prompt: str
    model: str | None = None
    workdir: str
    tools: list[str] | None = None  # Claude only: allow-list entries, e.g. "Bash(git *)"
    max_budget_usd: float | None = None
    max_turns: int | None = None
    timeout_s: int = 600
    json_schema: dict | None = None
    resume_session: str | None = None
    # Stage 1: one engine session per call. call_id is the new session's ID and names the raw
    # log (log_dir/<run_id>/<call_id>.<engine>.jsonl); None keeps the Stage 0 layout.
    call_id: str | None = None
    # Folders the agent must never read (the project: hidden tests and reference solutions).
    deny_read: list[str] = Field(default_factory=list)


class RunResult(BaseModel):
    run_id: str
    engine: str
    status: Status
    result_text: str | None = None
    structured: dict | None = None
    cost_usd: float | None = None
    tokens: dict | None = None
    session_id: str | None = None
    log_path: str
    # Extras the kernel/viewer need; all derivable from the raw log.
    model: str | None = None
    turns: int | None = None
    duration_s: float | None = None
    detail: str | None = None  # why the status was chosen (error text, subtype, ...)


class AgentEvent(BaseModel):
    """An engine event already translated to the common schema (minus the run-level fields
    the event writer fills in). See log/events.py for the full on-disk record."""

    type: str
    summary: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    time: str | None = None  # engine timestamp when it has one


OnEvent = Callable[[AgentEvent], None]


@runtime_checkable
class Proc(Protocol):
    def lines(self) -> Iterator[str]: ...  # stdout, line by line, without newline
    def signal(self, sig: int) -> None: ...  # delivered to the agent's process tree
    def wait(self, timeout_s: float) -> int | None: ...
    def is_alive(self) -> bool: ...  # true while ANY process of the tree is alive
    def stderr_tail(self) -> str: ...  # last few KB of stderr (auth/start-up errors live here)


@runtime_checkable
class Executor(Protocol):
    def start(self, argv: list[str], env: dict[str, str], cwd: str, stdin_text: str | None = None) -> Proc: ...


class Engine(Protocol):
    name: str

    def run(self, spec: RunSpec, executor: Executor, on_event: OnEvent | None = None) -> RunResult: ...
    def version(self, executor: Executor, cwd: str) -> str | None: ...
    def permission_summary(self, spec: RunSpec) -> dict: ...


# ---------------------------------------------------------------------------
# Helpers shared by both adapters (engine-neutral: they only use the Proc protocol)
# ---------------------------------------------------------------------------

_EOF = object()


def read_lines_until(proc: Proc, deadline: float) -> Iterator[str | None]:
    """Yield stdout lines until EOF. Yields None once if the deadline passes first.

    Proc.lines() blocks, so it is drained on a thread; the caller's loop stays
    responsive to the deadline even when the agent goes silent.
    """
    q: queue.Queue = queue.Queue()

    def pump() -> None:
        try:
            for line in proc.lines():
                q.put(line)
        finally:
            q.put(_EOF)

    threading.Thread(target=pump, daemon=True).start()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            yield None
            return
        try:
            item = q.get(timeout=min(remaining, 0.5))
        except queue.Empty:
            continue
        if item is _EOF:
            return
        yield item


def kill_sequence(proc: Proc, grace_s: float = 5.0) -> bool:
    """Interrupt -> terminate -> kill, each followed by a short wait.

    Returns True when nothing of the tree is left alive. We never trust exit
    codes here; is_alive() asks the executor about the whole tree.
    """
    import signal as _signal

    steps = [_signal.SIGINT, _signal.SIGTERM, getattr(_signal, "SIGKILL", 9)]
    for sig in steps:
        if not proc.is_alive():
            return True
        try:
            proc.signal(sig)
        except Exception:
            pass  # best effort: the next, harder signal follows anyway
        end = time.monotonic() + grace_s
        while time.monotonic() < end and proc.is_alive():
            time.sleep(0.1)
    return not proc.is_alive()


def clean_env(env: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in env.items() if k.upper() not in FORBIDDEN_ENV}


_JSON_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool,
               "integer": int, "number": (int, float), "null": type(None)}


def schema_errors(schema: dict, value: Any, path: str = "$") -> list[str]:
    """A deliberately small JSON-Schema check (type/properties/required/items/enum).

    The engines validate structured output themselves; this is our independent
    second look so `bad_answer` doesn't depend on trusting the engine.
    """
    errs: list[str] = []
    t = schema.get("type")
    if t:
        types = t if isinstance(t, list) else [t]
        ok = any(isinstance(value, _JSON_TYPES[x]) and not (x in ("integer", "number") and isinstance(value, bool))
                 for x in types if x in _JSON_TYPES)
        if not ok:
            return [f"{path}: expected {t}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in enum")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errs.append(f"{path}: missing required '{key}'")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                errs += schema_errors(sub, value[key], f"{path}.{key}")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            errs += schema_errors(schema["items"], item, f"{path}[{i}]")
    return errs
