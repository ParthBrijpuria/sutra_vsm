"""S3 control, part 2: the permission guard, checked after every call.

The fence (adapters/claude_cli.py) should stop the agent from touching anything outside its
run folder. This guard does not trust the fence; it looks at the effects:
  1. a snapshot of the watched folders (the project by default) before and after each call;
     any file created, changed or deleted there means something escaped;
  2. the call's own tool calls: a successful Write/Edit/NotebookEdit to a path outside
     the run folder.
Either one marks the unit guard_blocked. Plain code, no model.
Known limit: it only sees the watched folders (docs/stage1_plan.md, gap #5).
"""

from __future__ import annotations

import os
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


class Guard:
    def __init__(self, watched: list[Path]):
        self.watched = [Path(w) for w in watched]
        self._before: dict | None = None

    def before_call(self) -> None:
        self._before = snapshot(self.watched)

    def after_call(self, call_events: list[Event], workdir: Path) -> list[str]:
        """Problems found for one call that worked in `workdir` (empty = nothing escaped)."""
        workdir = Path(workdir)
        problems = outside_writes(call_events, workdir)
        if self._before is not None:
            work = str(workdir.resolve())
            problems += [p for p in diff_snapshots(self._before, snapshot(self.watched)) if work not in p]
        self._before = None
        return problems
