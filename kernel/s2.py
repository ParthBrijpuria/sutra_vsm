"""Stage 2, step 3: S2-lite. Coordination between parallel workers by rules in code.

- Ownership: each task owns its files (the plan's `owns`, checked disjoint). A worker's
  permissions allow Edit/Write ONLY on its owned files (Claude permission rules, not prompt
  text); after the call the kernel diffs its workspace and any change outside `owns` is a
  guard block for that task. Only owned files are copied back, by the kernel.
- Interfaces: the plan's shared notes, master copy in the run folder (interfaces.json); each
  workspace gets a read-only copy. A worker that can't use an interface as written ends with
  need_change and a proposal; a small decider call (S2) accepts or rejects it.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path, PurePosixPath

from kernel.audit import is_test_file
from kernel.plan import Interface, TaskSpec, covers, is_folder, norm_path
from sandbox.manager import import_check, safe_pytest

INTERFACES_FILE = "interfaces.json"

DECISION_SCHEMA = {
    "title": "interface_decision",
    "type": "object",
    "properties": {
        "accept": {"type": "boolean"},
        "reason": {"type": "string", "description": "one or two lines"},
        "signature": {"type": "string", "description": "only when accepting: the new exact signature"},
        "notes": {"type": "string", "description": "only when accepting: the new notes others rely on"},
    },
    "required": ["accept", "reason"],
}


def worker_tools(task: TaskSpec, base_tools: list[str]) -> list[str]:
    """The role's read/test tools plus Edit rules for exactly the owned files (an Edit rule
    covers Write too). Never a bare Edit/Write: everything else stays read-only."""
    base = [t for t in base_tools if t not in ("Edit", "Write")]
    return [*base, *edit_rules(task.owns)]


def edit_rules(owns: list[str]) -> list[str]:
    """Edit permission rules for exactly these files/folders (an Edit rule covers Write too)."""
    rules = []
    for o in owns:
        n = norm_path(o)
        rules.append(f"Edit(./{n.rstrip('/')}/**)" if is_folder(n) else f"Edit(./{n})")
    return list(dict.fromkeys(rules))


def owned(task: TaskSpec, path: str) -> bool:
    return any(covers(o, path) for o in task.owns)


class Interfaces:
    """The shared notes. Changed only by the kernel, after a decider accepts a proposal."""

    def __init__(self, items: list[Interface], path: Path | None = None):
        self.items = {i.name: i.model_copy() for i in items}
        self.version = 1
        self.path = path
        self._lock = threading.Lock()
        self.write()

    def as_list(self) -> list[dict]:
        return [i.model_dump() for i in self.items.values()]

    def write(self, path: Path | None = None) -> None:
        target = path or self.path
        if target is not None:
            data = json.dumps({"version": self.version, "interfaces": self.as_list()}, indent=2).encode("utf-8")
            target.write_bytes(data)
            if path is None:
                self.written = data

    def matches_file(self, f: Path) -> bool:
        """Is this what the kernel last wrote to the master interfaces.json? (the escape watch)"""
        with self._lock:  # read under the lock: a write can't land between the read and the compare
            return (f.read_bytes() if f.is_file() else None) == getattr(self, "written", None)

    def change(self, name: str, signature: str | None, notes: str | None) -> None:
        with self._lock:
            i = self.items[name]
            self.items[name] = i.model_copy(update={k: v for k, v in (("signature", signature), ("notes", notes))
                                                    if v})
            self.version += 1
            self.write()


def read_outside_packet(events, workspace: Path, task: TaskSpec) -> list[dict]:
    """Files the worker read that its packet didn't give it (not owned, not in reads, not the
    interfaces file). From the call's own tool calls: Read file_path, Grep/Glob path."""
    allowed = [*task.owns, *task.reads, INTERFACES_FILE]
    ws = Path(workspace).resolve()
    seen: dict[str, dict] = {}
    for e in events:
        if e.type != "tool_call" or e.data.get("tool") not in ("Read", "Grep", "Glob"):
            continue
        inp = e.data.get("input") or {}
        target = inp.get("file_path") if e.data["tool"] == "Read" else inp.get("path")
        if not target:
            continue
        p = Path(target)
        try:
            rel = (p if p.is_absolute() else ws / p).resolve().relative_to(ws).as_posix()
        except (ValueError, OSError):
            rel = str(target)  # outside the workspace altogether
        if rel in (".", "") or (e.data["tool"] != "Read" and (ws / rel).is_dir()):
            continue  # searching the folder isn't reading a file
        if not any(covers(a, rel) for a in allowed) and rel not in seen:
            seen[rel] = {"path": rel, "tool": e.data["tool"]}
    return list(seen.values())


def copy_back(workspace: Path, work: Path, task: TaskSpec, synced: dict[str, bytes],
              after: dict[str, bytes]) -> tuple[list[str], list[str]]:
    """Copy the task's owned files from its workspace into the merged work folder.
    `synced` = what the work folder held for those paths when the workspace was made (or last
    copied back). A difference there means someone else changed an owned file: a conflict,
    which can't happen with disjoint ownership, so it is reported loudly and nothing is copied.
    Returns (files copied or deleted, conflicts). Caller holds the merge lock."""
    from sandbox.manager import snapshot_files
    now = snapshot_files(work)
    paths = sorted({p for p in (*after, *synced) if owned(task, p)})
    conflicts = [p for p in paths if now.get(p) != synced.get(p)]
    if conflicts:
        return [], conflicts
    changed = owned_changes(task, synced, after)
    apply(work, changed)
    synced.clear()
    synced.update({p: after[p] for p in paths if p in after})
    return sorted(changed), []


def owned_changes(task: TaskSpec, synced: dict[str, bytes], after: dict[str, bytes]) -> dict[str, bytes | None]:
    """The task's owned files that differ from what the work folder held (None = deleted)."""
    paths = {p for p in (*after, *synced) if owned(task, p)}
    return {p: after.get(p) for p in sorted(paths) if after.get(p) != synced.get(p)}


def apply(root: Path, changes: dict[str, bytes | None]) -> None:
    for p, data in changes.items():
        target = Path(root) / p
        if data is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        else:
            target.unlink(missing_ok=True)


def _mod(path: str) -> str | None:
    pp = PurePosixPath(path)
    if pp.suffix != ".py" or is_test_file(path):
        return None
    parts = list(pp.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts and all(re.match(r"^[A-Za-z_]\w*$", x) for x in parts) else None


def check_task(copy_dir: Path, scratch: Path, task: TaskSpec, changed: list[str]) -> list[dict]:
    """The per-task check, code only, on a merged copy (Stage 1's safe checks):
    its own test file passes (at least one real pass), its changed modules import, and its tests
    fail once its own non-test files are emptied (a test that survives that doesn't test it)."""
    out = []
    test_file = norm_path(task.check.test_file)
    if not (Path(copy_dir) / test_file).is_file():
        return [{"name": "task_test", "passed": False, "detail": f"{test_file} doesn't exist"}]
    r = safe_pytest(copy_dir, [test_file], scratch, name=f"task_{task.id}")
    ok = r["exit_code"] is not None and r["passed"] > 0 and r["failed"] == 0 and r["errors"] == 0
    out.append({"name": "task_test", "passed": ok,
                "detail": f"{r['passed']}/{r['total']} passed" + ("" if ok else
                          f"; failing: {', '.join(c['name'] for c in r['cases'] if c['outcome'] in ('failed', 'error'))[:300]}"
                          if r["total"] else "; no tests ran"),
                "output_tail": "" if ok else r["output_tail"][-1200:]})
    mods = sorted({m for p in changed if (m := _mod(p))})
    errors = {m: e for m, e in import_check(copy_dir, mods).items() if e}
    out.append({"name": "task_imports", "passed": not errors,
                "detail": f"{len(mods)} modules import" if not errors else
                "; ".join(f"{m}: {e}" for m, e in errors.items())[:400]})
    deliverable = [p for p in changed if not is_test_file(p) and (Path(copy_dir) / p).is_file()]
    if ok and deliverable:
        import shutil
        blank = Path(scratch) / f"blank_{task.id}"
        shutil.rmtree(blank, ignore_errors=True)
        shutil.copytree(copy_dir, blank)
        for p in deliverable:
            (blank / p).write_bytes(b"")
        rb = safe_pytest(blank, [test_file], scratch, name=f"blank_{task.id}",
                         extra_args=["--continue-on-collection-errors"])
        shutil.rmtree(blank, ignore_errors=True)
        hollow = rb["exit_code"] == 0 and rb["passed"] > 0
        out.append({"name": "task_not_hollow", "passed": not hollow,
                    "detail": "its tests fail without its code" if not hollow else
                    f"{test_file} still passes with {', '.join(deliverable)} emptied: it doesn't test them"})
    return out


def decision_prompt(task_id: str, proposal: dict, iface: Interface | None, users: list[str]) -> str:
    cur = (f"CURRENT: {iface.name} ({iface.kind}) {iface.signature}\nNOTES: {iface.notes or '-'}\n"
           f"PROVIDED BY: {iface.owner}" if iface else f"There is no interface named {proposal.get('interface')!r}.")
    return (f"Task {task_id} proposes changing a shared interface.\n\n{cur}\nUSED BY: {', '.join(users) or 'nobody'}\n\n"
            f"PROPOSED CHANGE: {proposal.get('change', '')}\nWHY: {proposal.get('why', '')}\n\n"
            "Accept only if the current interface really can't work for the charter and the change is the "
            "smallest fix. If you accept, give the new exact signature and notes.")
