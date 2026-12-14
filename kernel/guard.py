"""S3 control, part 2: the permission guard, checked after every call.

The fence (adapters/claude_cli.py) should stop the agent from touching anything outside its
run folder. This guard does not trust the fence; it looks at the effects:
  1. a snapshot of the watched folders (the project by default) before and after each call;
     any file created, changed or deleted there means something escaped;
  2. the call's own tool calls: a successful Write/Edit/NotebookEdit to a path outside
     the run folder.
Either one marks the unit guard_blocked. Plain code, no model.
Known limit: it only sees the watched folders (docs/stage1_plan.md, gap #5).

Stage 2: calls run in parallel, so each call has its own before-snapshot (keyed by call id),
and a change seen during a call's window is reported with the worker and task of every call
that was running then. A delegated worker is also held to its OWNED files: any other file
changed in its copy is an ownership violation (ownership_violations).
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from log.events import Event

SKIP_DIRS = {"var", ".venv", "node_modules", ".git", "__pycache__", ".pytest_cache", "dist",
             ".mypy_cache", ".ruff_cache"}
WRITE_TOOLS = {"Write", "Edit", "NotebookEdit", "MultiEdit"}


def snapshot(roots: list[Path]) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for root in roots:
        root = Path(root)
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info")]
            for name in filenames:
                p = os.path.join(dirpath, name)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                snap[p] = (st.st_mtime_ns, st.st_size)
    return snap


def diff_snapshots(before: dict, after: dict) -> list[str]:
    changed = [f"changed {p}" for p in after if p in before and after[p] != before[p]]
    added = [f"created {p}" for p in after if p not in before]
    removed = [f"deleted {p}" for p in before if p not in after]
    return sorted(changed + added + removed)


def _inside(path: str, workdir: Path) -> bool:
    try:
        p = Path(path)
        p = (workdir / p) if not p.is_absolute() else p
        p = p.resolve()
        w = workdir.resolve()
        return p == w or w in p.parents
    except (OSError, ValueError):
        return False


def outside_writes(events: list[Event], workdir: Path) -> list[str]:
    """Successful file-tool writes whose target is outside the run folder."""
    failed = {e.data.get("call_id") for e in events if e.type == "tool_result" and e.data.get("is_error")}
    denied = {e.data.get("call_id") for e in events if e.type == "permission_denied"}
    hits = []
    for e in events:
        if e.type != "tool_call" or e.data.get("tool") not in WRITE_TOOLS:
            continue
        if e.data.get("call_id") in failed | denied:
            continue
        target = (e.data.get("input") or {}).get("file_path") or (e.data.get("input") or {}).get("notebook_path")
        if target and not _inside(str(target), workdir):
            hits.append(f"{e.data.get('tool')} {target}")
    return hits


def _norm(path: str) -> str:
    path = path.replace("\\", "/")
    return path[2:] if path.startswith("./") else path


def ownership_violations(before: dict[str, str], after: dict[str, str], owned: set[str] | list[str],
                         ignore: tuple[str, ...] = ("__pycache__/", ".pytest_cache/")) -> list[str]:
    """Files a worker changed in its copy that it doesn't own. `before`/`after` map relative
    path -> content (sandbox.manager.snapshot_files); paths use forward slashes."""
    owned = {_norm(o) for o in owned}
    out = []
    for path in sorted(set(before) | set(after)):
        if before.get(path) == after.get(path) or path in owned:
            continue
        if any(path.startswith(i) or f"/{i}" in path for i in ignore) or path.endswith(".pyc"):
            continue
        what = "created" if path not in before else "deleted" if path not in after else "changed"
        out.append(f"{what} {path}")
    return out


class Guard:
    def __init__(self, watched: list[Path]):
        self.watched = [Path(w) for w in watched]
        self._before: dict[str, dict] = {}
        self._who: dict[str, str] = {}  # call_id -> "W1 · T2" for the calls running now
        self._lock = threading.Lock()

    def before_call(self, token: str = "-", who: str = "") -> None:
        snap = snapshot(self.watched)
        with self._lock:
            self._before[token] = snap
            self._who[token] = who

    def after_call(self, call_events: list[Event], workdir: Path, token: str = "-") -> list[str]:
        """Problems found for one call that worked in `workdir` (empty = nothing escaped)."""
        workdir = Path(workdir)
        problems = outside_writes(call_events, workdir)
        with self._lock:
            before = self._before.pop(token, None)
            others = [w for t, w in self._who.items() if t != token and w]
            self._who.pop(token, None)
        if before is not None:
            work = str(workdir.resolve())
            changed = [p for p in diff_snapshots(before, snapshot(self.watched)) if work not in p]
            if changed and others:
                # Parallel calls share the watched folder: say who else was running in that window.
                changed = [f"{p} (also running then: {', '.join(others)})" for p in changed]
            problems += changed
        return problems
