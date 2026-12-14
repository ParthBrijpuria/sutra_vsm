"""Stage 2, step 2: the planner's output, checked by code, and the task graph.

The planner (one Sonnet call, read-only, --json-schema "plan") splits the charter into tasks.
Code, not the model, decides whether the plan is usable:
  - task ids unique; every dependency exists; the graph is a DAG (NetworkX);
  - each task OWNS files that no other task owns (a folder overlaps every file under it):
    this is the first S2 rule, and later the permission fence and the guard enforce it;
  - each task's own check test file is one of its owned files;
  - every charter done check is covered by some task; at most `max_tasks` tasks;
  - every shared interface has exactly one providing task, and a task that USES an interface
    depends (directly or not) on the task that provides it.
One repair call gets the error list; a plan still invalid sends the unit back to execute.

taskgraph.json (the run folder) is the NetworkX node-link graph plus each task's live status,
rewritten on every change.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, ValidationError

from kernel.charter import Charter, _inline_refs

if TYPE_CHECKING:
    import networkx as nx


def _nx():
    """networkx is imported on first use: it costs ~1 s, and most runs (execute mode) never plan."""
    import networkx
    return networkx

TASK_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,23}$")
FORBIDDEN_OWNS = {".git", ".claude", ".codex", "claude.md", "agents.md", ".mcp.json", "interfaces.json"}
STATUSES = ("pending", "ready", "running", "checking", "rework", "done", "failed", "blocked", "need_change",
            "waiting")


class Uses(BaseModel):
    provides: list[str] = Field(default_factory=list, description="interface names this task creates")
    uses: list[str] = Field(default_factory=list, description="interface names this task calls")


class TaskCheck(BaseModel):
    test_file: str = Field(description="the pytest file this task writes for its own check (one of its owns), "
                                       "e.g. tests/test_money.py")
    what: str = Field(description="what that test proves, in one line")


class TaskSpec(BaseModel):
    id: str = Field(description="short id: T1, T2, ...")
    title: str = Field(description="a few words")
    goal: str = Field(description="what this task must make true, in 1-3 sentences")
    depends_on: list[str] = Field(default_factory=list, description="ids of tasks that must be done first")
    owns: list[str] = Field(description="files (or folders ending in /) only this task may create or change, "
                                        "relative paths; include its test file")
    reads: list[str] = Field(default_factory=list, description="other files it needs to read")
    interfaces: Uses = Field(default_factory=Uses)
    done_checks: list[str] = Field(default_factory=list, description="charter done check ids this task covers")
    check: TaskCheck
    size: Literal["small", "medium", "large"] = "small"


class Interface(BaseModel):
    name: str = Field(description="e.g. to_money, Ledger.add_expense, sharing/money.py")
    kind: Literal["function", "class", "method", "module", "constant", "data", "file", "other"] = "function"
    signature: str = Field(description="exact signature or shape, e.g. to_money(value) -> Decimal")
    owner: str = Field(description="id of the one task that provides it")
    notes: str = Field("", description="behaviour others can rely on (errors raised, rounding, order)")


class Plan(BaseModel):
    tasks: list[TaskSpec]
    interfaces: list[Interface] = Field(default_factory=list)
    layout: str = Field("", description="one paragraph: how the files fit together")


def plan_schema() -> dict:
    s = _inline_refs(Plan.model_json_schema())
    s["title"] = "plan"  # also how a scripted test engine recognises the call
    return s


# ---------------------------------------------------------------------------
# Paths: ownership is by path, and a folder covers everything under it
# ---------------------------------------------------------------------------

def norm_path(p: str) -> str:
    p = (p or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    if p.endswith("/**"):
        p = p[:-3] + "/"
    return p


def is_folder(p: str) -> bool:
    return norm_path(p).endswith("/")


def covers(owned: str, path: str) -> bool:
    """Does owning `owned` (a file, or a folder ending in /) cover `path`?"""
    o, p = norm_path(owned), norm_path(path)
    if is_folder(o):
        return p.startswith(o) or p + "/" == o
    return o == p.rstrip("/")


def overlap(a: str, b: str) -> bool:
    return covers(a, b) or covers(b, a)


def path_problem(p: str) -> str | None:
    n = norm_path(p)
    if not n or n == "/":
        return "empty path"
    pp = PurePosixPath(n.rstrip("/"))
    if pp.is_absolute() or re.match(r"^[A-Za-z]:", n):
        return "absolute path"
    if ".." in pp.parts:
        return "goes outside the folder (..)"
    if any(ch in n for ch in "*?[]"):
        return "wildcards aren't allowed (own a folder with a trailing /)"
    if any(part.lower() in FORBIDDEN_OWNS for part in pp.parts):
        return "a protected name (.git, agent config, interfaces.json)"
    return None


def owner_of(path: str, tasks: list[TaskSpec]) -> str | None:
    for t in tasks:
        if any(covers(o, path) for o in t.owns):
            return t.id
    return None


# ---------------------------------------------------------------------------
# Validation (code)
# ---------------------------------------------------------------------------

def graph(plan: Plan) -> nx.DiGraph:
    g = _nx().DiGraph()
    for t in plan.tasks:
        g.add_node(t.id)
    for t in plan.tasks:
        for d in t.depends_on:
            if d in g:
                g.add_edge(d, t.id)  # d before t
    return g


def width(g: nx.DiGraph) -> int:
    """How many tasks can run side by side: the largest topological generation."""
    if not g.number_of_nodes() or not _nx().is_directed_acyclic_graph(g):
        return 0  # no tasks, or a cycle: nothing can run side by side
    return max(len(gen) for gen in _nx().topological_generations(g))


def validate(plan: Plan, charter: Charter, max_tasks: int = 8) -> list[str]:
    errors: list[str] = []
    tasks = plan.tasks
    ids = [t.id for t in tasks]
    if not tasks:
        return ["the plan has no tasks"]
    if len(tasks) > max_tasks:
        errors.append(f"{len(tasks)} tasks; at most {max_tasks} allowed")
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"task id {i} is used more than once")
    for i in ids:
        if not TASK_ID.match(i):
            errors.append(f"task id {i!r} must be short letters/digits (e.g. T1)")
    known = set(ids)
    for t in tasks:
        for d in t.depends_on:
            if d == t.id:
                errors.append(f"{t.id} depends on itself")
            elif d not in known:
                errors.append(f"{t.id} depends on {d}, which isn't a task")
    g = graph(plan)
    if not _nx().is_directed_acyclic_graph(g):
        cyc = _nx().find_cycle(g)
        errors.append("dependency cycle: " + " -> ".join([a for a, _b in cyc] + [cyc[0][0]]))

    # ownership: the S2 rule
    for t in tasks:
        if not t.owns:
            errors.append(f"{t.id} owns no files")
        for o in t.owns:
            prob = path_problem(o)
            if prob:
                errors.append(f"{t.id} owns {o!r}: {prob}")
        for a_i, a in enumerate(t.owns):  # overlapping entries inside one task are just redundant
            for b in t.owns[a_i + 1:]:
                if norm_path(a) == norm_path(b):
                    errors.append(f"{t.id} lists {a!r} twice in owns")
    for i, a in enumerate(tasks):
        for b in tasks[i + 1:]:
            clash = [(x, y) for x in a.owns for y in b.owns if overlap(x, y)]
            for x, y in clash:
                errors.append(f"{a.id} and {b.id} both own {norm_path(x) if covers(y, x) else norm_path(y)} "
                              f"({x!r} / {y!r}): every file has one owner")
    for t in tasks:
        tf = t.check.test_file
        if path_problem(tf) or is_folder(tf):
            errors.append(f"{t.id}'s check test_file {tf!r} must be a file path")
        elif not PurePosixPath(norm_path(tf)).name.startswith("test_") or not tf.endswith(".py"):
            errors.append(f"{t.id}'s check test_file {tf!r} must be a pytest file named test_*.py")
        elif not any(covers(o, tf) for o in t.owns):
            errors.append(f"{t.id}'s check test_file {tf!r} isn't in its owns")
        for r in t.reads:
            prob = path_problem(r)
            if prob and "protected" not in prob:
                errors.append(f"{t.id} reads {r!r}: {prob}")

    # coverage of the charter
    dc_ids = [d.id for d in charter.done_checks]
    for t in tasks:
        for d in t.done_checks:
            if d not in dc_ids:
                errors.append(f"{t.id} covers {d}, which isn't a charter done check")
    covered = {d for t in tasks for d in t.done_checks}
    missing = [d for d in dc_ids if d not in covered]
    if missing:
        errors.append(f"charter done checks no task covers: {', '.join(missing)}")

    # interfaces: one owner each; users depend on the provider
    names = [i.name for i in plan.interfaces]
    for n in sorted({n for n in names if names.count(n) > 1}):
        errors.append(f"interface {n} is declared more than once")
    declared = {i.name: i for i in plan.interfaces}
    providers: dict[str, list[str]] = {}
    for t in tasks:
        for n in t.interfaces.provides:
            providers.setdefault(n, []).append(t.id)
    for n, iface in declared.items():
        if iface.owner not in known:
            errors.append(f"interface {n}: owner {iface.owner} isn't a task")
        who = providers.get(n, [])
        if who and who != [iface.owner]:
            errors.append(f"interface {n} is provided by {', '.join(who)} but owned by {iface.owner}: one provider")
    for n, who in providers.items():
        if n not in declared:
            errors.append(f"{', '.join(who)} provides {n}, which isn't in the interfaces list")
    acyclic = _nx().is_directed_acyclic_graph(g)
    for t in tasks:
        for n in t.interfaces.uses:
            iface = declared.get(n)
            if iface is None:
                errors.append(f"{t.id} uses {n}, which isn't in the interfaces list")
            elif iface.owner != t.id and iface.owner in known and acyclic and iface.owner not in _nx().ancestors(g, t.id):
                errors.append(f"{t.id} uses {n} from {iface.owner} but doesn't depend on {iface.owner}")
    # file deps: a task reads (and its test imports) only its own files and its ancestors' files;
    # another task's file may not exist yet, or may change under it, while it runs
    for t in tasks:
        up = _nx().ancestors(g, t.id) if acyclic else set()
        for r in t.reads:
            owner = owner_of(r, tasks)
            if owner and owner != t.id and owner not in up:
                errors.append(f"{t.id} reads {r} owned by {owner} but doesn't depend on {owner}")
    return errors


def parse(structured: object) -> tuple[Plan | None, list[str]]:
    try:
        return Plan.model_validate(structured or {}), []
    except ValidationError as e:
        return None, [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:12]]


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def prompt(charter: Charter, files: list[str], max_tasks: int) -> str:
    lines = ["Split this job into tasks for parallel workers. You plan; you do not write code.", "",
             "GOAL (the user's words):", charter.goal, "",
             "TRANSFORMATION (what will exist at the end):", charter.transformation, "",
             "DONE CHECKS (every one must be covered by some task):",
             *[f"- {d.id}: {d.test_idea}" for d in charter.done_checks], ""]
    if charter.constraints:
        lines += ["CONSTRAINTS:", *[f"- {c.text}" for c in charter.constraints], ""]
    lines += ["FILES IN THE FOLDER NOW:", *([f"- {f}" for f in files] or ["(empty)"]), "",
              "RULES (code checks every one; a plan that breaks one is sent back once, then dropped):",
              f"- At most {max_tasks} tasks. Make tasks that can run AT THE SAME TIME where the work allows; "
              "a chain of tasks that each wait for the last is no better than one worker.",
              "- Every file has exactly one owner: `owns` lists the files (or folders ending in /) only that task "
              "may create or change. No two tasks may own the same file or overlapping folders. Prefer files "
              "over folders. A package's __init__.py belongs to exactly one task.",
              "- Each task writes its own pytest file (check.test_file, named test_*.py, listed in its owns) whose "
              "tests prove its part works; test functions covering charter check dcN are named test_dcN_...",
              "- `interfaces` is the shared contract between tasks: every function/class/module one task provides "
              "and another uses, with its exact signature and the behaviour others rely on. Each has exactly one "
              "owner task, which lists it under interfaces.provides; users list it under interfaces.uses and "
              "must depend on the owner.",
              "- A task that only glues others together (e.g. a public facade) depends on them.",
              "- A done check that needs several tasks' files (e.g. 'all modules import', an end-to-end result) "
              "belongs to a task that depends on all of them, never to one that runs before they exist.",
              "- Workers see only their task, the interfaces, and the files they own or read. Put what they need "
              "in `goal`, `reads` and the interface notes.",
              "- A task may read (and its test may import) only its own files and files owned by tasks it depends "
              "on: a file another task owns is listed in `reads` only if this task depends on that task.",
              "- If the job really is one small piece, return ONE task: that's a fine answer."]
    return "\n".join(lines)


def repair_prompt(errors: list[str]) -> str:
    return ("Code checked your plan and found these problems:\n" + "\n".join(f"- {e}" for e in errors) +
            "\n\nReturn the whole corrected plan (same format). Keep what was fine.")


# ---------------------------------------------------------------------------
# The task graph with live statuses
# ---------------------------------------------------------------------------

class TaskGraph:
    def __init__(self, plan: Plan, path: Path | None = None):
        self.plan = plan
        self.g = graph(plan)
        self.path = path
        self.tasks = {t.id: t for t in plan.tasks}
        self.status: dict[str, str] = {t.id: "pending" for t in plan.tasks}
        self.info: dict[str, dict] = {t.id: {} for t in plan.tasks}  # worker, cost, check, rework, cause
        self._lock = threading.Lock()  # worker threads set "checking"; the file is rewritten whole
        self.on_change = None  # callable(task_id, status, info): the kernel logs task_status

    @property
    def width(self) -> int:
        return width(self.g)

    def order(self) -> list[str]:
        """Deterministic: by topological depth, then task id."""
        depth = {n: i for i, gen in enumerate(_nx().topological_generations(self.g)) for n in gen}
        return sorted(self.g.nodes, key=lambda n: (depth[n], n))

    def set(self, task_id: str, status: str, **info) -> None:
        assert status in STATUSES, status
        with self._lock:
            self.status[task_id] = status
            self.info[task_id].update(info)
            self._save()
        if self.on_change:
            self.on_change(task_id, status, info)

    def to_json(self) -> dict:
        data = _nx().node_link_data(self.g, edges="edges")
        for node in data["nodes"]:
            t = self.tasks[node["id"]]
            node.update(title=t.title, owns=t.owns, size=t.size, done_checks=t.done_checks,
                        status=self.status[t.id], **self.info[t.id])
        return {"graph": data, "width": self.width, "order": self.order(),
                "interfaces": [i.model_dump() for i in self.plan.interfaces], "layout": self.plan.layout}

    def save(self) -> None:
        with self._lock:
            self._save()

    def _save(self) -> None:
        if self.path is not None:
            self.written = json.dumps(self.to_json(), indent=2, default=str).encode("utf-8")
            self.path.write_bytes(self.written)

    def matches_file(self, f: Path) -> bool:
        """Is this what the kernel last wrote to taskgraph.json? (the escape watch)"""
        with self._lock:  # read under the lock: a write can't land between the read and the compare
            return (f.read_bytes() if f.is_file() else None) == getattr(self, "written", None)
