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
import re
import threading
from pathlib import Path
from typing import Callable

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
    path -> content (sandbox.manager.snapshot_files); paths use forward slashes. An owned entry
    ending in / is a folder and covers every file under it (kernel.plan.covers)."""
    from kernel.plan import covers
    owned = [_norm(o) for o in owned]
    out = []
    for path in sorted(set(before) | set(after)):
        if before.get(path) == after.get(path) or any(covers(o, path) for o in owned):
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


class EscapeWatch:
    """Stage 2: code a worker RUNS (its tests, `node file.js`) can write anywhere the user can,
    not just where its Edit rules allow. The project guard above skips var/, and the ownership
    diff only sees the worker's own copy, so the kernel keeps its own record of the places that
    matter and compares the disk with it after every task call and around every copy and check:
      - the merged work folder: a manifest that only the kernel's copy-back changes;
      - var/runs/<id>: frozen at the start, except the files the kernel rewrites
        (taskgraph.json, interfaces.json), which must match what the kernel last wrote;
      - var/logs/<id>*: append-only (a log may grow, never change or vanish; new files are raw
        logs named after a call id).
    A mismatch names every call that ran since the last clean check: the disk can't say who."""

    RAW_LOG = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.")

    def __init__(self, work: Path, run_dir: Path, logs_dir: Path, run_id: str,
                 kernel_files: dict[str, Callable[[Path], bool]] | None = None, skip: tuple[str, ...] = ()):
        from sandbox.manager import snapshot_files
        self.work, self.run_dir = Path(work), Path(run_dir)
        self.kernel_files = kernel_files or {}  # run-dir file name -> does this content match?
        self.skip = skip  # run-dir folders kept by someone else (Stage 3: children/ has the children's own)
        self.manifest = snapshot_files(self.work)
        self.run_files = self._run_snapshot()
        self.log_paths = [Path(logs_dir) / f"{run_id}.events.jsonl", Path(logs_dir) / run_id]
        self.marks = self._log_marks({})[0]
        self.live: dict[str, str] = {}  # token -> "W1 · T2" for calls/checks running now
        self.overlap: dict[str, set[str]] = {}  # token -> labels that ran at the same time
        self.window: set[str] = set()  # labels that ran since the last clean check
        self.lock = threading.RLock()
        self._n = 0

    # -- who was running ---------------------------------------------------------------------
    def enter(self, label: str) -> str:
        with self.lock:
            self._n += 1
            token = f"{self._n}"
            self.overlap[token] = set(self.live.values())
            for t in self.live:
                self.overlap[t].add(label)
            self.live[token] = label
            self.window.add(label)
            return token

    def leave(self, token: str) -> set[str]:
        """Labels that ran alongside this one (for blaming an ownership change honestly)."""
        with self.lock:
            self.live.pop(token, None)
            return self.overlap.pop(token, set())

    # -- the record ---------------------------------------------------------------------------
    def merged(self, changes: dict[str, bytes | None]) -> None:
        """The kernel's copy-back wrote these files into work (None = deleted)."""
        with self.lock:
            for p, data in changes.items():
                if data is None:
                    self.manifest.pop(p, None)
                else:
                    self.manifest[p] = data

    def _run_snapshot(self) -> dict[str, bytes]:
        from sandbox.manager import snapshot_files
        return {p: b for p, b in snapshot_files(self.run_dir).items()
                if p not in self.kernel_files and not p.startswith(self.skip)}

    def _log_marks(self, old: dict) -> tuple[dict, list[str]]:
        import hashlib
        files: list[Path] = []
        for lp in self.log_paths:
            if lp.is_file():
                files.append(lp)
            elif lp.is_dir():
                files += [p for p in sorted(lp.rglob("*")) if p.is_file()]
        marks, problems = {}, []
        for f in files:
            key = str(f)
            try:
                data = f.read_bytes()
            except OSError:
                continue
            if key in old:
                size, digest = old[key]
                if len(data) < size or hashlib.sha256(data[:size]).hexdigest() != digest:
                    problems.append(f"changed {key} (a log may only grow)")
            elif f.parent != self.log_paths[0].parent and not self.RAW_LOG.match(f.name):
                problems.append(f"created {key}")
            marks[key] = (len(data), hashlib.sha256(data).hexdigest())
        problems += [f"deleted {k}" for k in old if k not in marks]
        return marks, problems

    def problems(self) -> list[str]:
        """Empty when the disk matches the record. Call with no kernel write in flight."""
        from sandbox.manager import snapshot_files
        with self.lock:
            now = snapshot_files(self.work)
            out = [f"{'created' if p not in self.manifest else 'deleted' if p not in now else 'changed'} work/{p}"
                   for p in sorted(set(now) | set(self.manifest)) if now.get(p) != self.manifest.get(p)
                   and not p.endswith(".pyc")]
            run_now = self._run_snapshot()
            out += [f"{'created' if p not in self.run_files else 'deleted' if p not in run_now else 'changed'} "
                    f"{self.run_dir.name}/{p}" for p in sorted(set(run_now) | set(self.run_files))
                    if run_now.get(p) != self.run_files.get(p)]
            for name, ok in self.kernel_files.items():
                if not ok(self.run_dir / name):
                    out.append(f"changed {self.run_dir.name}/{name} (not what the kernel wrote)")
            marks, bad = self._log_marks(self.marks)
            out += bad
            if not out:
                self.marks = marks
                self.window = set(self.live.values())
            return out

    def suspects(self) -> list[str]:
        with self.lock:
            return sorted(self.window | set(self.live.values()))
