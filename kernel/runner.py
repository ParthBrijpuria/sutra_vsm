"""Helpers shared by the kernel: engine lookup, the agent-config guard, run-id lookup.

Runs themselves are units (kernel/unit_runner.py). The Stage 0 single-agent run was removed
once units existed: only the latest stage runs, old runs still replay from their events.
The kernel never builds an agent command and never starts a process itself: it asks an
Engine adapter to run a RunSpec on an Executor provided by the sandbox.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from adapters.base import Engine
from kernel import config
from log.events import EventLog
from sandbox.manager import LocalSandbox


ENGINES = frozenset({"claude", "codex"})  # names make_engine knows


def make_engine(name: str) -> Engine:
    # The only place engine names map to adapter classes.
    if name == "claude":
        from adapters.claude_cli import ClaudeEngine
        return ClaudeEngine(log_dir=config.LOGS)
    if name == "codex":
        from adapters.codex_cli import CodexEngine
        from sandbox.manager import agent_python_scripts
        return CodexEngine(log_dir=config.LOGS, home_root=config.VAR / "codex-home",
                           path_prepend=[agent_python_scripts()])
    raise ValueError(f"unknown engine {name}")


def _config_guard(sandbox: LocalSandbox, log: EventLog, *, when: str, remove: bool) -> None:
    """Rule 3: agent-written config files are logged, and removed before a resume."""
    found = sandbox.remove_config_files() if remove else sandbox.config_files()
    if found:
        log.ours("config_file_written", f"{when}: {', '.join(found)}", files=found, when=when, removed=remove)


def latest_run_id() -> str | None:
    files = sorted(config.LOGS.glob("*.events.jsonl"), key=lambda p: p.stat().st_mtime)
    return files[-1].name.split(".")[0] if files else None


def resolve_run_id(prefix: str) -> str:
    if prefix in ("last", "latest"):
        rid = latest_run_id()
        if not rid:
            raise KeyError("no runs yet")
        return rid
    matches = {p.name.split(".")[0] for p in config.LOGS.glob(f"{prefix}*.events.jsonl")}
    if len(matches) != 1:
        raise KeyError(f"{len(matches)} runs match '{prefix}'")
    return matches.pop()


def copy_reference_overlay(starter: Path, reference: Path, dest: Path) -> None:
    shutil.copytree(starter, dest, dirs_exist_ok=True)
    shutil.copytree(reference, dest, dirs_exist_ok=True)
