"""Apply structural changes to a run at checkpoints and observe their effect.

One mode (docs/one_mode_plan.md #3, mid-work divide) adds `promote`: a running task of a unit's delegation
becomes a child unit. The change is prepared and applied here like a split (checkpoint, carve, org graph);
the delegation itself runs the child in the task's own thread (kernel/delegate.py) and keeps the task
running until the child reports. Rollback (`reverse`): the carve is released and the child retired, so a
child still running is cancelled at its next call and its task goes back to the queue with its partial
files; a child that already reported keeps its merged result (the task stays done).
"""

from __future__ import annotations

import copy
import hashlib
import importlib
import re
import threading
import time
from base64 import b64decode, b64encode
from collections import Counter, defaultdict
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import replace

from kernel import checkpoint, config, restructure as rs, s5
from kernel.charter import Charter
from kernel.child import ChildSpec, REGISTRY_FILE, parent_charter, push_registry
from kernel.contracts import Registry, build_charters, make_registry, validate_registry
from kernel.functions import HUMAN, table_of
from kernel.plan import Plan as TaskPlan, TaskGraph, TaskSpec, covers, overlap, path_problem
from kernel.s2 import apply
from kernel.tree import tree_of
from sandbox.manager import snapshot_files

CHECKS = []
measure = None  # Optional score(ctx, unit_id). Lower is better.
WINDOW_S = 2.0
FUNCTION = {"split": "creating_children", "merge": "creating_children", "reassign": "budget_allocation",
            "recharter": "quality_bar", "adjust_rights": None, "promote": "creating_children"}
_checkpoints = ContextVar("restructure_checkpoints", default=None)


def _state(tree):
    with tree._lock:
        return tree.extra.setdefault("restructure_protocol", {"lock": threading.RLock(), "pending": {}, "tasks": {},
                                                             "promoted": {}})


def save_checkpoint(ctx):
    """Save protocol state with the human pause, after the run's queues have drained."""
    tree = tree_of(ctx)
    state = _state(tree)
    with state["lock"]:
        observation = state.get("observation")
        ctx.checkpoint["restructure"] = {
            "pending": {uid: {"specs": [sp.checkpoint() for sp in specs], "interfaces": interfaces}
                        for uid, (specs, interfaces) in state["pending"].items()},
            "tasks": {uid: [{"task": task.model_dump(), "status": tg.status[task.id], "info": tg.info[task.id]}
                            for tg, task in rows] for uid, rows in state["tasks"].items()},
            "promoted": {uid: {tid: sp.checkpoint() for tid, sp in specs.items()}
                         for uid, specs in state["promoted"].items()},
            "observation": observation.checkpoint() if isinstance(observation, _Change) else observation,
            "retired_units": sorted(tree.extra.get("retired_units", ())),
            "orggraph": {**tree.og.to_json(), "history": tree.og.history} if tree.og is not None else None,
        }


def restore_checkpoint(ctx):
    """Restore the protocol before any unit can resume its queue."""
    saved = ctx.checkpoint.get("restructure")
    if not saved:
        return
    tree = tree_of(ctx)
    state = _state(tree)
    with state["lock"]:
        for uid, entry in saved["pending"].items():
            state["pending"][uid] = ([ChildSpec.restore(sp, ctx.clarifications) for sp in entry["specs"]],
                                     entry["interfaces"])
        for uid, entries in saved["tasks"].items():
            rows = []
            for entry in entries:
                task = TaskSpec.model_validate(entry["task"])
                # The source graph has already saved its transfer. The resumed rollback has its own snapshot.
                source = TaskGraph(TaskPlan(tasks=[task.model_copy(update={"depends_on": []})]))
                source.status[task.id], source.info[task.id] = entry["status"], entry["info"]
                rows.append((source, task))
            state["tasks"][uid] = rows
        for uid, specs in (saved.get("promoted") or {}).items():
            state["promoted"][uid] = {tid: ChildSpec.restore(sp, ctx.clarifications) for tid, sp in specs.items()}
        state["observation"] = saved["observation"]
        tree.extra["retired_units"] = set(saved["retired_units"])
        if saved["orggraph"] is not None:
            from kernel.org import run_graph
            tree.og = run_graph(ctx, saved["orggraph"])


def restore_carves(ctx):
    """A new ledger has no holds. Re-establish prepaid splits before any new call reserves funds."""
    state = _state(tree_of(ctx))
    with state["lock"]:
        promoted = list(state["promoted"].get(ctx.unit_id, {}).values())
        for sp in promoted:
            sp.prepaid = True  # a promoted child resumed after a human pause finds its carve held again
        for sp in [*state["pending"].get(ctx.unit_id, ([], []))[0], *promoted]:
            key = _carve_key(sp)
            with ctx.ledger._lock:
                if key not in ctx.ledger.reserved:
                    _, refusal = ctx.ledger.reserve(key, sp.usd, sp.turns)
                    if refusal is not None:
                        from kernel.unit import UnitStatus
                        from kernel.unit_runner import UnitStop
                        raise UnitStop(UnitStatus.budget_short, refusal[1])


def _unit_spec(tree, uid):
    parent, _, cid = uid.rpartition(".")
    org = getattr(tree.live.get(parent), "org", None)
    return org, cid, org.specs.get(cid) if org else None


def _charter(tree, uid):
    live = tree.live.get(uid)
    sp = _unit_spec(tree, uid)[2]
    return sp.charter if sp is not None else parent_charter(live)


def _owner(ctx, plan):
    tree, table = tree_of(ctx), table_of(ctx)
    units = plan.affected or [plan.unit]
    def lineage(uid):
        path = []
        while uid is not None:
            path.append(uid)
            uid = tree.og.units[uid]["parent"]
        return path

    common = set.intersection(*(set(lineage(uid)) for uid in units))
    function = FUNCTION[plan.op]
    if plan.op == "adjust_rights":
        rights = plan.rights or {}
        function = rights.get("function")
        if rights.get("from") not in rs.LEVELS or rights.get("to") not in rs.LEVELS:
            return HUMAN
        if rs.LEVELS.index(rights["to"]) < rs.LEVELS.index(rights["from"]):
            common.discard(plan.unit)
    for uid in lineage(plan.unit):
        if uid in common and table.right(uid, function) == "decide":
            return uid
    return HUMAN


def validate(ctx, plan, *, decided_by=None):
    """Return (ok, rule, detail). A policy hook can refuse a change before any transfer."""
    tree = tree_of(ctx)
    if plan.op not in FUNCTION or tree.og is None or plan.unit not in tree.og.units:
        return False, "assignment", "The plan needs a unit in a running org graph."
    for uid in plan.affected or [plan.unit]:
        if uid not in tree.og.units or (uid not in tree.live and _unit_spec(tree, uid)[2] is None):
            return False, "assignment", f"{uid} has no current assignment."
    for name in ("oscillation", "decide"):
        module = _optional_module(f"kernel.{name}")
        if module is not None and module.check not in CHECKS:
            module.register(CHECKS)
    owner = _owner(ctx, plan)
    rule, detail = "authority", f"{owner} may decide {plan.op}."
    from kernel import decide
    for check in CHECKS:
        if check is decide.check:
            if _state(tree).get("observation") is not None:
                return False, "observation", "A structural change is still being measured."
            ok, rule, detail = check(ctx, plan, decided_by=decided_by)
        else:
            ok, rule, detail = check(ctx, plan)
        if not ok:
            return ok, rule, detail
    if decided_by != HUMAN and (owner == HUMAN or decided_by not in (None, owner)):
        return False, "authority", f"{owner} holds the decision right for {plan.op}."
    return True, rule, detail


def _optional_module(name):
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name != name:
            raise


def _score(ctx, unit, *, since=None):
    if measure is not None:
        return float(measure(ctx, unit))
    health = _optional_module("kernel.health")
    check = getattr(health, "check", None)
    if check is None:
        return None
    from log.events import read_events
    check(ctx)
    # A scheduler poll may already have emitted the same signal. Read the current records so
    # deduplication and poll cadence do not turn a known problem into a zero score.
    # Before a change: the last window. After it: everything since it was applied.
    cutoff = time.time() - _window() if since is None else since
    signals = {health.signal_key(e.data): e.data for e in read_events(ctx.log.path)
               if e.type == "health_signal" and e.data["unit_id"] == unit
               and e.data["window"]["end"] >= cutoff}
    return float(len(signals))


def _window():
    if measure is not None:
        return WINDOW_S
    return float((config.load_engines().get("health") or {}).get("window_s", WINDOW_S))


def _evaluate_split(ctx, plan, decision=None):
    """The split's groups from the evaluator on the unit's current slice. `decision`: one the unit's own
    mid-work divide already made and checked (kernel/midwork.py); else the evaluator runs here."""
    from kernel import mode, org
    tree = tree_of(ctx)
    source = tree.live[plan.unit]
    charter = _charter(tree, plan.unit)
    if decision is None:
        decision = org.decide_structure(source, charter, mode.choose("unfold", None, charter.model_dump()),
                                        purpose="restructure")
    if decision.chosen != "unfold":
        raise rs.PlanError(decision.reason)
    children = decision.best["children"]
    # Build the registry before pausing. These calls are charged to the existing unit.
    registry, why = make_registry(source, charter, children, decision.ag, decision.coupling or {},
                                  source.sandbox.base / "restructure" / REGISTRY_FILE, purpose="restructure")
    if registry is None:
        raise rs.PlanError(why)
    specs = build_charters(source, charter, children, decision.ag, registry, purpose="restructure")
    graph = copy.deepcopy(tree.og.to_json())
    record = next(u for u in graph["units"] if u["unit_id"] == plan.unit)
    record["budget"].update(carved_usd=source.ledger.budget_usd, spent_usd=source.ledger.spent_usd)
    for sp in specs:
        if source.owns is not None:
            sp.owns = [p for p in sp.owns if any(covers(o, p) for o in source.owns)]
    if source.owns is None:  # the root holds its whole folder: record the paths that move
        record["owns"] = sorted({*record["owns"], *(p for sp in specs for p in sp.owns)})
        tree.og.update(plan.unit, owns=record["owns"])
    groups = [{**g, "owns": sp.owns, "sources": sp.sources, "charter": sp.charter.model_dump()}
              for g, sp in zip(children, specs)]
    result = replace(rs.split(graph, plan.unit, groups, plan.reason), id=plan.id)
    result.interfaces = registry.as_list()
    return result


def _write(ctx, changes):
    if not changes:
        return
    watches = [w for w in (ctx.box_watch, getattr(ctx.org, "watch", None),
                           getattr(ctx.delegation, "watch", None)) if w is not None]
    with ExitStack() as stack:
        for watch in watches:
            stack.enter_context(watch.lock)
        apply(ctx.sandbox.work, changes)
        for watch in watches:
            watch.merged(changes)
    _expect_files(ctx, changes)


def _expect_files(ctx, changes):
    cp = (_checkpoints.get() or {}).get(ctx.unit_id)
    if cp is not None:
        for p, contents in changes.items():
            if contents is None:
                cp["workspace"].pop(p, None)
            else:
                cp["workspace"][p] = hashlib.sha256(contents).hexdigest()


@contextmanager
def _paused(contexts, reason, shallow=()):
    """Pause each context with its subtree, or only its own calls when its id is in `shallow`."""
    paused = []
    token = _checkpoints.set({})
    try:
        for ctx in sorted(contexts, key=lambda c: (c.depth, c.unit_id)):
            if checkpoint.is_paused(ctx):
                if not any(p.unit_id in tree_of(ctx).path(ctx.unit_id) and cp.get("subtree", True)
                           for p, cp in paused):
                    raise rs.PlanError(f"{ctx.unit_id} already has a checkpoint pause")
            cp = checkpoint.pause(ctx, reason, subtree=ctx.unit_id not in shallow)
            if cp is None:
                raise rs.PlanError(f"{ctx.unit_id} did not reach a checkpoint")
            paused.append((ctx, cp))
            _checkpoints.get()[ctx.unit_id] = cp
        yield
    finally:
        for ctx, cp in reversed(paused):
            checkpoint.resume(ctx, cp, reason)
        _checkpoints.reset(token)


def _set_charter(target, value):
    for key in Charter.model_fields:
        setattr(target, key, getattr(value, key))


def _taskgraph(delegation, tasks, old):
    ids = {t.id for t in tasks}
    tasks = [t.model_copy(update={"depends_on": [p for p in t.depends_on if p in ids]}) for t in tasks]
    tg = TaskGraph(old.plan.model_copy(update={"tasks": tasks}), old.path)
    for tid in old.tasks.keys() & tg.tasks.keys():
        tg.status[tid], tg.info[tid] = old.status[tid], dict(old.info[tid])
    delegation.tg = delegation.sched.tg = tg
    delegation._watch(tg)
    tg.save()
    return tg


def _carve_key(sp):
    return f"carve:{sp.cid}#{sp.attempt}"


def _encode_files(files):
    return {p: b64encode(b).decode("ascii") if b is not None else None for p, b in files.items()}


def _decode_files(files):
    return {p: b64decode(b) if b is not None else None for p, b in files.items()}


def _activity_checks(ctx, plan):
    """Audit M5: a reassigned activity takes the done checks it delivers, unless an activity the source
    keeps also delivers them. The money share is taken at the checkpoint (`_Change._reassign_activity`)."""
    move = plan.moves[0] if plan.moves else None
    if move is None or move["kind"] != "activity" or any(m["kind"] == "done_check" for m in plan.moves):
        return plan
    tree = tree_of(ctx)
    frm = move["from"]
    record = tree.og.units.get(frm) if tree.og is not None else None
    ag = getattr(getattr(_unit_spec(tree, frm)[0], "decision", None), "ag", None)
    if record is None or ag is None:
        return plan
    by_id = {a.id: a for a in ag.activities}
    activity = by_id.get(move["item"])
    if activity is None:
        return plan
    kept = {d for aid in record.get("activities", ()) if aid != activity.id and aid in by_id
            for d in by_id[aid].done_checks}
    checks = [d for d in activity.done_checks if d in record.get("done_checks", ()) and d not in kept]
    return replace(plan, moves=[*plan.moves, *({"kind": "done_check", "item": d, "from": frm, "to": move["to"]}
                                                for d in checks)])


def _current_plan(ctx, plan):
    """A structural snapshot records the original carve. S3 approves the actual unused share."""
    if plan.op == "reassign":
        return _activity_checks(ctx, plan)
    if plan.op != "merge":
        return plan
    live = tree_of(ctx).live.get(plan.unit)
    if live is None and not plan.target:
        return plan
    remaining = max(0, live.ledger.left_usd() or 0) if live is not None else 0
    target = plan.target or next((m["to"] for m in plan.moves if m["kind"] == "budget"), None)
    if target is None:
        return plan
    moves = [m for m in plan.moves if m["kind"] != "budget"]
    if remaining:
        moves.append({"kind": "budget", "item": remaining, "from": plan.unit, "to": target})
    return replace(plan, moves=moves)


class _Change:
    def __init__(self, ctx, plan, owner):
        self.ctx, self.plan, self.owner = ctx, plan, owner
        self.tree = tree = tree_of(ctx)
        self.state = _state(tree)
        self.og = tree.og
        with tree._lock:
            self.units = dict(tree.live)
        self.specs = {uid: _unit_spec(tree, uid) for uid in self.og.units}
        self.ids = set(plan.affected or [plan.unit])
        self.affected = self.ids
        self.undo = []
        self.registry_updates = {}
        self.tasks = []
        self.files = []
        self.local_files = {}
        self.baseline = None
        self.applied_at = None
        self.next_ready_check = 0.0
        self.discarded = []
        self.before = {}

    def shallow(self):
        """Audit M2: a merge into the parent changes the parent's own state (its charter, carves and held
        work) and the merged unit. The parent's other children keep running, so it is paused alone."""
        plan = self.plan
        parent = plan.unit.rpartition(".")[0]  # unit ids are dotted paths (also after the unit was merged)
        if plan.op == "merge" and parent and (plan.target or parent) == parent:
            return {parent}
        return set()

    def contexts(self):
        shallow = self.shallow()
        with self.tree._lock:
            return [self.tree.live[u] for u in sorted(self.affected)
                    if u in self.tree.live and not (self.affected - shallow).intersection(self.tree.path(u)[:-1])]

    def score(self, *, applied=False):
        subjects = set(self.ids)
        if applied:
            subjects.update(unit["unit_id"] for unit in self.plan.add)
        since = self.applied_at if applied else None
        scores = [_score(self.ctx, uid, since=since) for uid in sorted(subjects)]
        return sum(scores) if scores and all(s is not None for s in scores) else None

    def exercised(self):
        """True once the new structure has produced evidence to measure. Units the change created start
        with none, so each must finish or be audited as often as a repeated-failure signal needs; a
        unit that never reaches an audit stops blocking after EXERCISE_CAP windows. Changes to
        existing units are measured on the plain window."""
        if measure is not None or self.applied_at is None or not self.plan.add:
            return True
        if time.time() - self.applied_at >= EXERCISE_CAP * _window():
            return True
        from log.events import read_events
        health = _optional_module("kernel.health")
        need = int(((config.load_engines().get("health") or {}).get("audit_failures")) or 2)
        units = self.tree.og.units if self.tree.og is not None else {}
        workers = [n["unit_id"] for n in self.plan.add if n["unit_id"] in units]
        audits, finished = Counter(), set()
        for e in read_events(self.ctx.log.path):
            if health._timestamp(e) < self.applied_at:
                continue
            if e.type == "unit_finished":
                finished.add(e.unit_id)
            elif e.type in {"audit_verdict", "task_check", "spot_check"}:
                audits[e.unit_id] += 1
        return all(u in finished or audits[u] >= need for u in workers)

    def prepare(self):
        plan = self.plan
        if plan.op == "split":
            source = self.units.get(plan.unit)
            if source is None or not plan.add:
                raise rs.PlanError("A split needs a live source and at least two child groups.")
            if source.depth >= self.tree.max_depth or len(plan.add) > self.tree.units_left():
                raise rs.PlanError("The split exceeds the run's depth or unit limit.")
            from kernel.mode import unfold_config
            cfg = unfold_config()
            if len(plan.add) > int(cfg.get("max_children", 4)):
                raise rs.PlanError("The split exceeds the child limit.")
            if not 2 <= len(plan.add) or any(n["parent"] != plan.unit for n in plan.add):
                raise rs.PlanError("Invalid split groups.")
            left = source.ledger.left_usd()
            if left is not None and sum(n["budget_usd"] for n in plan.add) > left:
                raise rs.PlanError("The split exceeds the source's remaining budget.")
            flat = [(n["unit_id"], p) for n in plan.add for p in n["owns"]]
            if any(overlap(p, q) for i, (u, p) in enumerate(flat) for v, q in flat[i + 1:] if u != v):
                raise rs.PlanError("The split groups overlap.")
            if validate_registry(plan.interfaces, [{"cid": n["unit_id"].rsplit(".", 1)[-1],
                                                    "activities": n["activities"]} for n in plan.add], {}):
                raise rs.PlanError("The split registry names an invalid interface.")
        if plan.op == "promote":
            self._prepare_promote()
        for m in plan.moves:
            if m["kind"] == "owns":
                if path_problem(m["item"]) or covers(m["item"], REGISTRY_FILE):
                    raise rs.PlanError(f"Invalid ownership transfer: {m['item']}")
                record = self.og.units[m["from"]]
                owned = (any(covers(scope, m["item"]) for scope in record["owns"]) if plan.op in ("split", "promote")
                         else m["item"] in record["owns"])
                if not owned:
                    raise rs.PlanError(f"{m['from']} no longer owns {m['item']}")
        if plan.op == "reassign":
            item = plan.moves[0]
            frm, to = item["from"], item["to"]
            if frm != plan.unit or {frm, to} != self.ids or any(
                (move["from"], move["to"]) != (frm, to) for move in plan.moves
            ):
                raise rs.PlanError("A reassignment needs one source and one destination.")
            rs._check_reassignment(self.og.units, frm, to,
                                   [m["item"] for m in plan.moves if m["kind"] == "owns"])
        if plan.op == "recharter":
            old = _charter(self.tree, plan.unit)
            self.new_charter = Charter.model_validate({**old.model_dump(), **plan.charter})
            sp = self.specs[plan.unit][2]
            sources = sp.sources if sp is not None else [self.tree.goal]
            if not s5.check_charter(self.ctx, plan.unit, self.new_charter, sources):
                raise rs.PlanError("The new charter does not trace to the original goal.")
            if plan.unit == self.tree.root_id and self.new_charter.goal != old.goal and self.owner != HUMAN:
                raise rs.PlanError("Only the human may change the original goal.")
            if self.new_charter.budget != old.budget:
                raise rs.PlanError("A re-charter cannot change the ledger allocation.")
            if self.new_charter.decision_rights != old.decision_rights:
                raise rs.PlanError("Use a functions-table plan to change decision rights.")
        if plan.op in ("split", "merge", "promote"):
            uid = plan.unit if plan.op in ("split", "promote") else self.og.units[plan.unit]["parent"]
            if table_of(self.ctx).right(uid, "budget_allocation") == "never":
                raise rs.PlanError(f"{uid} cannot allocate the affected carves.")

    def _prepare_promote(self):
        plan = self.plan
        source = self.units.get(plan.unit)
        d = getattr(source, "delegation", None)
        if source is None or d is None or len(plan.add) != 1:
            raise rs.PlanError("A promotion needs a live delegating unit and one new child.")
        n = plan.add[0]
        tid = n["task"]
        if tid not in d.tg.tasks or d.tg.status[tid] == "done":
            raise rs.PlanError(f"{plan.unit} has no unfinished task {tid}.")
        if n["parent"] != plan.unit or not re.fullmatch(r"[A-Za-z0-9_-]+", n["unit_id"].rsplit(".", 1)[-1]):
            raise rs.PlanError("Invalid promotion target.")
        if source.depth >= self.tree.max_depth or self.tree.units_left() < 1:
            raise rs.PlanError("The promotion exceeds the run's depth or unit limit.")
        if len(self.tree.live) + 1 > int(self.tree.cfg["max_live_units"]):
            raise rs.PlanError("The promotion exceeds the run's live-unit limit.")
        task = d.tg.tasks[tid]
        if any(not any(covers(o, p) for o in task.owns) for p in n["owns"]):
            raise rs.PlanError(f"The child would own paths task {tid} doesn't own.")
        left = source.ledger.left_usd()
        if left is not None and (n["budget_usd"] or 0) > left + 1e-9:
            raise rs.PlanError("The promotion exceeds the unit's remaining budget.")

    def transfer(self):
        self._remember()
        if self.plan.op != "promote":  # the promoted task stays in its delegation, running, until the child reports
            self._transfer_tasks()
        plan = self.plan
        if plan.op in ("recharter", "adjust_rights") and plan.unit in self.units:
            unit = self.units[plan.unit]
            self.local_files[plan.unit] = snapshot_files(unit.sandbox.work)
        if plan.op == "split":
            self._split()
        elif plan.op == "promote":
            self._promote()
        elif plan.op == "merge":
            self._merge()
        elif plan.op == "recharter":
            self._recharter()
        elif plan.op == "reassign":
            self._reassign_activity()
            self._notify_reassignment()
        elif plan.op == "adjust_rights":
            rows = copy.deepcopy(table_of(self.ctx).rows)
            row = rows[plan.unit]["rights"]
            right = plan.rights
            if row.get(right["function"]) != right["from"] or right["to"] not in rs.LEVELS:
                raise rs.PlanError("The functions row changed before this proposal was applied.")
            if right["function"] == "goal_change" and right["to"] == "decide":
                raise rs.PlanError("Only the human may change the original goal.")
            row[right["function"]] = right["to"]
            self._rows(rows)
        self._transfer_files()

    def _remember(self):
        if self.baseline is None:
            return
        table = table_of(self.ctx)
        for uid in self.ids:
            org, cid, sp = self.specs[uid]
            live = self.units.get(uid)
            charter = _charter(self.tree, uid)
            d = getattr(live, "delegation", None)
            self.before[uid] = {
                "spec": sp.checkpoint() if sp is not None else None,
                "charter": charter.model_dump() if charter is not None else None,
                "row": copy.deepcopy(table.rows.get(uid)),
                "trimmed": {check: owner for check, owner in org.trimmed.items() if owner == cid} if org else {},
                "tasks": {"plan": d.tg.plan.model_dump(), "status": dict(d.tg.status),
                          "info": copy.deepcopy(d.tg.info)} if d is not None else None,
            }

    def checkpoint(self):
        return {"plan_id": self.plan.id, "plan": self.plan.as_dict(), "owner": self.owner,
                "baseline": self.baseline, "applied_at": self.applied_at, "due_at": time.time() + (self.due - time.monotonic()),
                "previous_version": self.previous_version, "log_offset": self.log_offset,
                "before_graph": self.before_graph, "applied_graph": self.applied_graph, "before": self.before,
                "registries": self.before_registries,
                "local_files": {uid: _encode_files(files) for uid, files in self.local_files.items()},
                "files": [{"source": src.unit_id, "dest": dst.unit_id, "changes": _encode_files(changes),
                           "before": _encode_files(before), "paths": paths}
                          for src, dst, changes, before, paths in self.files],
                "tasks": [{"source": src.ctx.unit_id, "id": task.id, "dest": dest}
                          for src, _, task, dest in self.tasks]}

    @classmethod
    def restore(cls, ctx, saved):
        change = cls(ctx, rs.Plan(**saved["plan"]), saved["owner"])
        change.baseline = saved["baseline"]
        change.applied_at = saved.get("applied_at")
        change.previous_version = saved["previous_version"]
        change.log_offset = saved["log_offset"]
        change.before_graph = saved["before_graph"]
        change.applied_graph = saved["applied_graph"]
        change.local_files = {uid: _decode_files(files) for uid, files in saved["local_files"].items()
                              if uid in change.units}
        for row in saved["files"]:
            source, dest = change.units.get(row["source"]), change.units.get(row["dest"])
            if source is not None and dest is not None:
                change.files.append((source, dest, _decode_files(row["changes"]), _decode_files(row["before"]),
                                     row["paths"]))
        change.undo.append(lambda: change._restore_assignments(saved))
        return change

    def _restore_assignments(self, saved):
        """Apply the undo records to the new run tree, whose old workers have already drained."""
        from log.events import read_events
        tree, plan = self.tree, self.plan
        events = read_events(self.ctx.log.path)[self.log_offset:]
        finished = {(e.unit_id, e.task_id) for e in events if e.type == "task_status" and e.data["status"] == "done"}
        merged = {e.data["unit_id"] for e in events if e.type == "merge_done" and not e.task_id
                  and e.data.get("unit_id")}
        table = table_of(self.ctx)
        if plan.op == "split":
            parent = tree.live.get(plan.unit)
            pending, _ = self.state["pending"].pop(plan.unit, ([], []))
            if parent is not None:
                specs = {sp.cid: sp for sp in pending}
                if parent.org is not None:
                    specs.update(parent.org.specs)
                for group in plan.add:
                    if sp := specs.get(group["unit_id"].rsplit(".", 1)[-1]):
                        _release_split(tree, parent, sp)
            for group in plan.add:
                uid = group["unit_id"]
                tree.extra.get("paused_children", {}).pop(uid, None)
        if plan.op == "promote":
            parent = tree.live.get(plan.unit)
            for group in plan.add:
                sp = self.state["promoted"].get(plan.unit, {}).pop(group["task"], None)
                if parent is not None and sp is not None:
                    _release_split(tree, parent, sp)
                tree.extra.get("paused_children", {}).pop(group["unit_id"], None)
            if not self.state["promoted"].get(plan.unit, True):
                self.state["promoted"].pop(plan.unit, None)
        for move in saved["tasks"]:
            uid, tid = move["dest"], move["id"]
            if uid in self.state["tasks"]:
                self.state["tasks"][uid] = [(tg, t) for tg, t in self.state["tasks"][uid] if t.id != tid]
                if not self.state["tasks"][uid]:
                    self.state["tasks"].pop(uid)
        for uid, old in saved["before"].items():
            live = tree.live.get(uid)
            org, cid, sp = _unit_spec(tree, uid)
            if old["spec"] is not None and org is not None:
                prior = ChildSpec.restore(old["spec"], org.ctx.clarifications)
                if sp is None:
                    org.specs[cid] = prior
                else:
                    sp.owns, sp.seed = prior.owns, prior.seed
                    _set_charter(sp.charter, prior.charter)
                org.trimmed.update(old["trimmed"])
            if live is not None:
                if live.owns is not None:
                    live.owns = list(self.before_graph["units_by_id"][uid]["owns"])
                d = live.delegation
                for assignment in (live.org, d):
                    if assignment is not None and old["charter"] is not None:
                        charter = Charter.model_validate(old["charter"])
                        charter.clarifications = list(live.clarifications)
                        _set_charter(assignment.charter, charter)
                if d is not None and old["tasks"] is not None:
                    prior = old["tasks"]
                    tg = TaskGraph(TaskPlan.model_validate(prior["plan"]), d.tg.path)
                    tg.status.update(prior["status"])
                    tg.info.update(prior["info"])
                    for move in saved["tasks"]:
                        dest, tid = move["dest"], move["id"]
                        if move["source"] == uid and dest in merged and (dest, tid) in finished:
                            tg.status[tid] = "done"
                    _restore_tasks(d, tg)
                    d._watch(tg)
            with table._lock:
                rows = dict(table.rows)
                if old["row"] is not None:
                    rows[uid] = old["row"]
                else:
                    rows.pop(uid, None)
                table.replace_rows(rows)
        tree.extra.get("retired_units", set()).difference_update(plan.remove)
        for uid, items in saved["registries"].items():
            org = getattr(tree.live.get(uid), "org", None)
            if org is not None and org.registry is not None:
                _publish_registry(org, items, "rollback")

    def _rows(self, rows):
        table = table_of(self.ctx)
        old = table.rows
        changed = {uid for uid in old.keys() | rows.keys() if old.get(uid) != rows.get(uid)}
        table.replace_rows(rows)

        def restore():
            with table._lock:
                table.replace_rows({**{u: r for u, r in table.rows.items() if u not in changed},
                                    **{u: old[u] for u in changed if u in old}})
        self.undo.append(restore)

    def _split(self):
        uid = self.plan.unit
        source = self.units[uid]
        parent = _charter(self.tree, uid)
        specs = []
        from kernel.child import limit_problems
        from kernel.mode import unfold_config
        cfg = unfold_config()
        omitted = [n for n in self.plan.add if not n["budget_usd"]]
        if omitted:
            left = source.ledger.left_usd()
            specified = sum(n["budget_usd"] for n in self.plan.add)
            share = (float(cfg.get("min_child_usd", 0.5)) if left is None else
                     round((left * (1 - cfg.get("parent_reserve", 0.2)) - specified) / len(omitted), 6))
            if share <= 0:
                raise rs.PlanError("No budget remains for the split's unpriced child groups.")
            for n in omitted:
                n["budget_usd"] = share
                self.plan.moves.append({"kind": "budget", "item": share, "from": uid, "to": n["unit_id"]})
        for n in self.plan.add:
            cid = n["unit_id"].rsplit(".", 1)[-1]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", cid):
                raise rs.PlanError(f"Invalid child id: {cid}")
            checks = [d for d in parent.done_checks if d.id in n["done_checks"]]
            sources = n.get("sources") or [d.source_trace for d in checks]
            charter = (Charter.model_validate(n["charter"]) if "charter" in n else
                       parent.model_copy(update={"goal": "YOUR PART: " + " ... ".join(sources),
                                                 "transformation": n["title"], "done_checks": checks}, deep=True))
            usd = n["budget_usd"]
            charter.budget.usd = usd
            turns_left = source.ledger.left_turns()
            turns = turns_left // (len(self.plan.add) + 1) if turns_left is not None else None
            charter.budget.turns = turns
            sp = ChildSpec(cid, charter, list(n["owns"]), usd, turns, title=n["title"], sources=sources,
                           share_usd=usd)
            problems = limit_problems(source, sp, {})
            if problems or not s5.check_charter(self.ctx, n["unit_id"], charter, sources):
                raise rs.PlanError(problems[0] if problems else f"{cid}'s sources are outside the original goal.")
            held, refused = source.ledger.reserve(_carve_key(sp), usd, turns)
            if refused:
                raise rs.PlanError(refused[1])
            self.tree.extra.setdefault("retired_units", set()).discard(n["unit_id"])
            sp.prepaid = True
            self.undo.append(lambda sp=sp: _release_split(self.tree, source, sp))
            specs.append(sp)
        pending = self.state["pending"]
        if uid in pending:
            raise rs.PlanError("This unfolding already has a pending structural assignment.")
        pending[uid] = (specs, copy.deepcopy(self.plan.interfaces))
        self.undo.append(lambda: pending.pop(uid, None))
        registry = getattr(source.org, "registry", None)
        old_items = registry.as_list() if registry is not None else []
        if {i["name"] for i in old_items} & {i["name"] for i in self.plan.interfaces}:
            raise rs.PlanError("The split duplicates an existing interface name.")
        self.registry_updates[uid] = [*old_items, *self.plan.interfaces]

    def _promote(self):
        """Audit-style hard limits again (kernel/child.limit_problems), then the carve: the task's share
        moves from the delegating unit's free money into a held carve, under its ledger lock."""
        from kernel.child import limit_problems
        uid = self.plan.unit
        source = self.units[uid]
        d = source.delegation
        n = self.plan.add[0]
        tid, cid = n["task"], n["unit_id"].rsplit(".", 1)[-1]
        charter = Charter.model_validate(n["charter"])
        usd, turns = n["budget_usd"], n.get("turns")
        charter.budget.usd, charter.budget.turns = usd, turns
        seed = dict((getattr(d, "promote_seeds", None) or {}).get(tid) or {})
        sp = ChildSpec(cid, charter, list(n["owns"]), usd, turns, title=n["title"], mode="auto",
                       sources=list(n.get("sources") or []), seed=seed, share_usd=usd)
        problems = limit_problems(source, sp, {})
        if problems or not s5.check_charter(self.ctx, n["unit_id"], charter, sp.sources):
            raise rs.PlanError(problems[0] if problems else f"{cid}'s sources are outside the original goal.")
        _held, refused = source.ledger.reserve(_carve_key(sp), usd, turns)
        if refused:
            raise rs.PlanError(refused[1])
        sp.prepaid = True
        self.tree.extra.setdefault("retired_units", set()).discard(n["unit_id"])
        promoted = self.state["promoted"].setdefault(uid, {})
        if tid in promoted:
            raise rs.PlanError(f"Task {tid} is already promoted.")
        promoted[tid] = sp

        def undo():
            mine = self.state["promoted"].get(uid, {})
            if mine.get(tid) is sp:
                mine.pop(tid)
            if not mine:
                self.state["promoted"].pop(uid, None)
            _release_split(self.tree, source, sp)  # retires the child: a running one stops at its next call
        self.undo.append(undo)

    def _merge(self):
        uid = self.plan.unit
        org, cid, sp = self.specs[uid]
        if org is None or sp is None:
            raise rs.PlanError("The source needs a parent assignment.")
        into = self.plan.target
        if into is None:
            into = next((m["to"] for m in self.plan.moves), self.og.units[uid]["parent"])
        src, dst = self.units.get(uid), self.units.get(into)
        self._merge_budget(org.ctx, src, dst, sp, self.specs[into][2])
        if dst is not None:
            charter = _charter(self.tree, into)
            old = charter.model_copy(deep=True)
            moved = {m["item"] for m in self.plan.moves if m["kind"] == "done_check"}
            checks = {d.id: d for d in [*charter.done_checks, *sp.charter.done_checks] if d.id in moved
                      or d in charter.done_checks}
            charter.done_checks = list(checks.values())
            if into != org.ctx.unit_id:
                charter.goal += f"\n\nADDITIONAL ASSIGNMENT:\n{sp.charter.goal}"
            self.undo.append(lambda: _set_charter(charter, old))
        if into == org.ctx.unit_id and hasattr(org, "merged_work"):
            # Audit M4: the parent now holds the merged unit's done checks and files, and its own worker
            # finishes them at the next poll instead of meeting them first as integration failures.
            dcs = [d.id for d in sp.charter.done_checks]
            held, held_paths = set(org.held), set(org.held_paths)
            org.held |= set(dcs)
            org.held_paths |= set(sp.owns)
            entry = (uid, dcs, list(sp.owns))
            org.merged_work.append(entry)

            def unhold():
                org.held, org.held_paths = held, held_paths
                if entry in org.merged_work:
                    org.merged_work.remove(entry)
            self.undo.append(unhold)
        retired = self.tree.extra.setdefault("retired_units", set())
        retired.add(uid)
        self.undo.append(lambda: retired.discard(uid))
        if self.baseline is not None:
            self.tree.extra.setdefault("reviewing_retirements", set()).add(uid)
            self.undo.append(lambda: checkpoint.release_retirements(self.tree, [uid]))
        old_row = table_of(self.ctx).rows
        self._rows({u: r for u, r in old_row.items() if u != uid})
        del org.specs[cid]
        self.undo.append(lambda: org.specs.__setitem__(cid, sp))
        trimmed = {check: owner for check, owner in org.trimmed.items() if owner == cid}
        for check in trimmed:
            org.trimmed.pop(check)
        self.undo.append(lambda: org.trimmed.update(trimmed))
        if org.registry is not None:
            replacement = into.rsplit(".", 1)[-1] if into != org.ctx.unit_id else None
            updated = []
            for item in org.registry.as_list():
                owner = replacement if item["owner"] == cid else item["owner"]
                users = list(dict.fromkeys(replacement if u == cid else u for u in item["users"]))
                users = [u for u in users if u is not None and u != owner]
                if owner is not None and users:
                    updated.append({**item, "owner": owner, "users": users})
            self.registry_updates[org.ctx.unit_id] = updated

    def _merge_budget(self, parent, src, dst, src_spec, dst_spec):
        if src is None:
            return  # its carve was already settled and the remainder returned
        source = src.ledger
        dest = dst.ledger if dst is not None else parent.ledger
        src_key = _carve_key(src_spec)
        sibling = dst is not None and parent is not dst
        dst_key = _carve_key(dst_spec) if sibling else None
        with parent.ledger._lock, source._lock, dest._lock:
            src_hold = parent.ledger.reserved.get(src_key)
            dst_hold = parent.ledger.reserved.get(dst_key) if sibling else None
            if src_hold is None or (sibling and dst_hold is None):
                raise rs.PlanError("A live carve settled while the merge was being prepared.")
            usd = max(0, source.left_usd() or 0)
            turns = max(0, source.left_turns() or 0)
            _shift_share(source, src_hold, -usd, -turns)
            if sibling:
                _shift_share(dest, dst_hold, usd, turns)
            _sync_spec(src_spec, source)
            if sibling:
                _sync_spec(dst_spec, dest)

        def restore():
            with parent.ledger._lock, source._lock, dest._lock:
                usable_usd = min(usd, max(0, dest.left_usd() or 0), max(0, parent.ledger.left_usd() or 0)
                                 if dst_hold is not parent.ledger.reserved.get(dst_key) else usd)
                usable_turns = min(turns, max(0, dest.left_turns() or 0))
                if dst_hold is not None and dst_hold is parent.ledger.reserved.get(dst_key):
                    _shift_share(dest, dst_hold, -usable_usd, -usable_turns)
                    _sync_spec(dst_spec, dest)
                if src_hold is parent.ledger.reserved.get(src_key):
                    _shift_share(source, src_hold, usable_usd, usable_turns)
                    _sync_spec(src_spec, source)
        self.undo.append(restore)

    def _recharter(self):
        from kernel.decide import parent_takes_over

        uid = self.plan.unit
        charter = _charter(self.tree, uid)
        old = charter.model_copy(deep=True)
        live = self.units.get(uid)
        dropped = parent_takes_over(self.ctx, uid, old, self.new_charter)
        _set_charter(charter, self.new_charter)
        self.undo.append(lambda: _set_charter(charter, old))
        message = f"Updated charter: {charter.goal}"
        if dropped:
            org, cid, _ = self.specs[uid]
            before = dict(org.trimmed)
            org.trimmed.update(dict.fromkeys(dropped, cid))
            self.undo.append(lambda: setattr(org, "trimmed", before))
            message = f"The parent took over done checks {', '.join(sorted(dropped))}. Finish the rest."
        if live is not None:
            path = live.run_dir / "charter.json"
            if path.exists():
                before = path.read_bytes()
                path.write_text(charter.model_dump_json(indent=2), encoding="utf-8")
                self.undo.append(lambda: path.write_bytes(before))
            with live._lock:
                live.notes.append(message)
            def restore_note():
                with live._lock:
                    if message in live.notes:
                        live.notes.remove(message)
            self.undo.append(restore_note)

    def _reassign_activity(self):
        """Audit M5: an activity moves with its done checks and the matching share of the source's money:
        the moved checks' share of its done checks (by activity count when the activity has none)."""
        plan = self.plan
        move = plan.moves[0]
        if move["kind"] != "activity":
            return
        frm, to = move["from"], move["to"]
        org, _, src_spec = self.specs[frm]
        dst_spec = self.specs[to][2]
        if org is None or src_spec is None or dst_spec is None:
            raise rs.PlanError("A reassignment needs both units' assignments.")
        moved = list(dict.fromkeys(m["item"] for m in plan.moves if m["kind"] == "done_check"))
        src_charter, dst_charter = src_spec.charter, dst_spec.charter
        checks = [d for d in src_charter.done_checks if d.id in moved]
        if len(checks) != len(moved):
            missing = sorted(set(moved) - {d.id for d in checks})
            raise rs.PlanError(f"{frm} no longer has done check {missing[0]}")
        activities = self.og.units[frm].get("activities") or []
        share = (len(checks) / len(src_charter.done_checks) if checks
                 else 1 / len(activities) if activities else 0.0)
        old_src, old_dst = list(src_charter.done_checks), list(dst_charter.done_checks)
        have = {d.id for d in old_dst}
        src_charter.done_checks = [d for d in old_src if d.id not in moved]
        dst_charter.done_checks = [*old_dst, *(d for d in checks if d.id not in have)]

        def restore_checks():
            src_charter.done_checks, dst_charter.done_checks = old_src, old_dst
        self.undo.append(restore_checks)
        for uid, charter in ((frm, src_charter), (to, dst_charter)):
            live = self.units.get(uid)
            path = live.run_dir / "charter.json" if live is not None else None
            if path is not None and path.exists():
                before = path.read_bytes()
                path.write_text(charter.model_dump_json(indent=2), encoding="utf-8")
                self.undo.append(lambda path=path, before=before: path.write_bytes(before))
        usd, turns = self._reassign_budget(org.ctx, frm, to, src_spec, dst_spec, share)
        if usd or turns:
            plan.moves.append({"kind": "budget", "item": usd, "turns": turns, "share": round(share, 6),
                               "from": frm, "to": to})

    def _reassign_budget(self, parent, frm, to, src_spec, dst_spec, share):
        ledger = parent.ledger
        src, dst = self.units.get(frm), self.units.get(to)
        src_key, dst_key = _carve_key(src_spec), _carve_key(dst_spec)
        org = self.specs[frm][0]
        with ledger._lock:
            src_hold, dst_hold = ledger.reserved.get(src_key), ledger.reserved.get(dst_key)
            if src is not None and src_hold is not None:
                usd = round(max(0, src.ledger.left_usd() or 0) * share, 6)
                turns = int(max(0, src.ledger.left_turns() or 0) * share)
            elif src is None and src_spec.cid not in org.results:  # not started: its share is still the spec
                usd = round((src_spec.usd or 0) * share, 6)
                turns = int((src_spec.turns or 0) * share)
            else:
                usd = turns = 0  # its carve has already settled
            if not usd and not turns:
                return 0.0, 0
            _move_share(src, src_hold, src_spec, -usd, -turns)
            _move_share(dst, dst_hold, dst_spec, usd, turns)

        def restore():
            with ledger._lock:
                dst_now = dst_hold if dst_hold is not None and dst_hold is ledger.reserved.get(dst_key) else None
                src_now = src_hold if src_hold is not None and src_hold is ledger.reserved.get(src_key) else None
                back_usd, back_turns = usd, turns
                if dst is not None and dst_now is not None:  # what the receiver already spent stays spent
                    back_usd = min(usd, max(0, dst.ledger.left_usd() or 0))
                    back_turns = min(turns, max(0, dst.ledger.left_turns() or 0))
                _move_share(dst, dst_now, dst_spec, -back_usd, -back_turns)
                _move_share(src, src_now, src_spec, back_usd, back_turns)
        self.undo.append(restore)
        return usd, turns

    def _notify_reassignment(self):
        move = self.plan.moves[0]
        desc = move["item"]
        if move["kind"] == "activity":
            org = self.specs[move["from"]][0]
            graph = getattr(getattr(org, "decision", None), "ag", None)
            activity = next((a for a in graph.activities if a.id == desc), None) if graph is not None else None
            if activity is not None:
                desc = f"{activity.name}: {', '.join(activity.outputs)}"
        for uid, message in ((move["from"], f"{move['item']} moved to {move['to']}."),
                             (move["to"], f"Take over {move['kind']} {desc} from {move['from']}.")):
            live = self.units.get(uid)
            if live is not None:
                live.notes.append(message)
                self.undo.append(lambda live=live, message=message: live.notes.remove(message)
                                 if message in live.notes else None)

    def _transfer_tasks(self):
        plan = self.plan
        split_dest = {n["unit_id"]: n for n in plan.add}
        moves = {(m["from"], m["item"]): m["to"] for m in plan.moves if m["kind"] == "task"}
        for uid in sorted(self.ids):
            d = getattr(self.units.get(uid), "delegation", None)
            if d is None:
                if any(u == uid for u, _ in moves):
                    raise rs.PlanError(f"{uid} has no task graph.")
                continue
            if plan.op == "merge" and uid == plan.unit:
                into = plan.target or next((m["to"] for m in plan.moves), self.og.units[uid]["parent"])
                # Done tasks stay done (their files move with the slice); the rest go to the survivor.
                moves.update({(uid, t): into for t in d.tg.tasks if d.tg.status[t] != "done"})
            if plan.op == "split" and uid == plan.unit:
                for tid, task in d.tg.tasks.items():
                    if d.tg.status[tid] == "done":
                        continue
                    matches = [u for u, n in split_dest.items()
                               if all(any(covers(p, f) for p in n["owns"]) for f in task.owns)]
                    if (uid, tid) not in moves:
                        if len(matches) != 1:
                            raise rs.PlanError(f"Split needs one group for pending task {tid}.")
                        moves[uid, tid] = matches[0]
            unknown = [t for u, t in moves if u == uid and t not in d.tg.tasks]
            if unknown:
                raise rs.PlanError(f"Unknown task {uid}/{unknown[0]}.")
        for (uid, tid), into in moves.items():
            src = self.units[uid].delegation
            tg = src.tg
            if tid in src.sched.lanes or tg.status[tid] in ("running", "checking", "rework"):
                raise rs.PlanError(f"Task {uid}/{tid} is still running.")
            if plan.op == "split" and tg.status[tid] == "done":
                continue
            for edge in [*tg.g.in_edges(tid), *tg.g.out_edges(tid)]:
                a, b = edge
                if tg.status[a] != "done" and tg.status[b] != "done" and moves.get((uid, a)) != moves.get((uid, b)):
                    raise rs.PlanError(f"Dependency {a} -> {b} still crosses the proposed boundary.")
            task = tg.tasks[tid]
            if plan.op == "reassign":
                transfers = [m["item"] for m in plan.moves if m["kind"] == "owns"]
                if not all(any(covers(o, p) for o in transfers) for p in task.owns):
                    raise rs.PlanError(f"Reassigning {tid} requires moving its owned files.")
            self.tasks.append((src, tg, task, into))
        for src in {src for src, _, _, _ in self.tasks}:
            old = src.tg
            removed = {t.id for d, _, t, _ in self.tasks if d is src}
            _taskgraph(src, [t for t in old.plan.tasks if t.id not in removed], old)
            self.undo.append(lambda src=src, old=old: _restore_tasks(src, old))
        for into in {into for _, _, _, into in self.tasks}:
            rows = [(tg, task) for _, tg, task, dst in self.tasks if dst == into]
            d = getattr(self.units.get(into), "delegation", None)
            if d is None:
                pending = self.state["tasks"].setdefault(into, [])
                pending.extend(rows)
                self.undo.append(lambda into=into: self.state["tasks"].pop(into, None))
            else:
                self.undo.append(_receive_tasks(d, rows))

    def _transfer_files(self):
        by_pair = defaultdict(list)
        for m in self.plan.moves:
            if m["kind"] == "owns":
                by_pair[m["from"], m["to"]].append(m["item"])
        for (frm, to), paths in by_pair.items():
            if self.plan.op in ("split", "promote"):
                continue  # a new child starts from the unit's current work (a promoted one, also its task's files)
            source, dest = self.units.get(frm), self.units.get(to)
            org = self.specs[frm][0]
            workspace = source or (org.ctx if org else None)
            if workspace is None:
                raise rs.PlanError(f"No workspace for {frm}.")
            data = snapshot_files(workspace.sandbox.work)
            start = workspace.sandbox.start_files
            change = {p: data.get(p) for p in set(data) | set(start) if any(covers(o, p) for o in paths)}
            if dest is not None and dest is not workspace:
                before = snapshot_files(dest.sandbox.work)
                conflicts = [p for p, value in change.items()
                             if before.get(p) not in (start.get(p), value)]
                if conflicts:
                    raise rs.PlanError(f"Conflicting file at the destination: {conflicts[0]}")
                self.files.append((workspace, dest, change, before, paths))
                _write(dest, change)
            elif dest is None:
                sp = self.specs[to][2]
                if sp is None:
                    raise rs.PlanError(f"No assignment for {to}.")
                old = sp.seed
                sp.seed = {**old, **change}
                self.undo.append(lambda sp=sp, old=old: setattr(sp, "seed", old))
            if self.plan.op != "merge":
                self._ownership(frm, paths, receiving=False)
            elif dest is not None:
                # The retired attempt may finish its report without re-merging these files.
                self._ownership(frm, paths, receiving=False)
            self._ownership(to, paths, receiving=True)

    def _ownership(self, uid, paths, *, receiving):
        live = self.units.get(uid)
        sp = self.specs[uid][2]
        for obj in (live, sp):
            if obj is None or obj.owns is None:
                continue
            old = obj.owns
            obj.owns = list(dict.fromkeys([*old, *paths])) if receiving else [p for p in old if p not in paths]
            self.undo.append(lambda obj=obj, old=old: setattr(obj, "owns", old))
        if live is not None and not receiving:
            start = dict(live.sandbox.start_files)
            current = snapshot_files(live.sandbox.work)
            for p in set(start) | set(current):
                if any(covers(o, p) for o in paths):
                    if p in current:
                        live.sandbox.start_files[p] = current[p]
                    else:
                        live.sandbox.start_files.pop(p, None)
            self.undo.append(lambda: setattr(live.sandbox, "start_files", start))

    def registries(self):
        self.before_registries = {}
        for uid, items in self.registry_updates.items():
            org = getattr(self.tree.live.get(uid), "org", None)
            if org is None or org.registry is None:
                continue
            old = copy.deepcopy(org.registry.as_list())
            self.before_registries[uid] = old
            _publish_registry(org, items, self.plan.reason)
            self.undo.append(lambda org=org, old=old: _publish_registry(org, old, "rollback"))

    def reverse(self):
        if hasattr(self, "applied_graph"):
            self._retain_split_work()
            self._retain_done_tasks()
        for uid, before in self.local_files.items():
            unit = self.units[uid]
            if not unit.sandbox.work.exists() or _verified(unit, self.log_offset):
                continue
            now = snapshot_files(unit.sandbox.work)
            discard = {p: before.get(p) for p in set(now) | set(before)
                       if p != REGISTRY_FILE and now.get(p) != before.get(p)}
            _write(unit, discard)
            self.discarded.extend(discard)
        for workspace, dest, changes, before, paths in reversed(self.files):
            if not dest.sandbox.work.exists():
                continue
            current = snapshot_files(dest.sandbox.work)
            now = {p: current.get(p) for p in set(current) | set(changes) if any(covers(o, p) for o in paths)}
            changed = {p: data for p, data in now.items() if data != changes.get(p)}
            whole = _verified(dest, self.log_offset)
            checked = _checked_files(dest, self.log_offset)
            retained = {p: data for p, data in changed.items() if whole or p in checked}
            discarded = changed.keys() - retained.keys()
            if retained and workspace.sandbox.work.exists():
                _write(workspace, retained)
            self.discarded.extend(discarded)
            _write(dest, {p: before.get(p) for p in set(now) | set(changes)})
        for undo in reversed(self.undo):
            undo()

    def _retain_split_work(self):
        for group in self.plan.add:
            child = self.tree.live.get(group["unit_id"])
            parent = self.tree.live.get(group["parent"])
            if child is None or parent is None or not child.sandbox.work.exists():
                continue
            whole = _verified(child, self.log_offset)
            checked = _checked_files(child, self.log_offset)
            before = child.sandbox.start_files
            now = snapshot_files(child.sandbox.work)
            changes = {p: now.get(p) for p in set(before) | set(now) if now.get(p) != before.get(p)
                       and any(covers(o, p) for o in group["owns"])}
            _write(parent, {p: b for p, b in changes.items() if whole or p in checked})
            self.discarded.extend(p for p in changes if not whole and p not in checked)

    def _retain_done_tasks(self):
        if not self.tasks:
            return
        from log.events import read_events
        statuses = {(e.unit_id, e.task_id): e.data["status"] for e in read_events(self.ctx.log.path)[self.log_offset:]
                    if e.type == "task_status"}
        for _, old, task, into in self.tasks:
            if statuses.get((into, task.id)) == "done":
                old.status[task.id] = "done"

    def restored_graph(self):
        """Undo structural differences while retaining progress outside the changed assignment."""
        current = self.og._snapshot()
        before, applied = self.before_graph, self.applied_graph
        rows = current["units_by_id"]
        old_rows, applied_rows = before["units_by_id"], applied["units_by_id"]
        deleted = set(applied_rows) - set(old_rows)
        for uid in list(rows):
            if any(ancestor in deleted for ancestor in self.tree.path(uid)):
                rows.pop(uid)
        for uid, old in old_rows.items():
            after = applied_rows.get(uid)
            if after is None:
                rows[uid] = copy.deepcopy(old)
            elif uid in rows:
                for k in old.keys() | after.keys():
                    if old.get(k) != after.get(k) and k != "budget":
                        if k in old:
                            rows[uid][k] = copy.deepcopy(old[k])
                        else:
                            rows[uid].pop(k, None)
            if uid in self.ids and (live := self.tree.live.get(uid)) is not None:
                rows[uid]["budget"].update(carved_usd=live.ledger.budget_usd, spent_usd=live.ledger.spent_usd)
        channels = [c for c in current["channels"]
                    if c["from"] in rows and c["to"] in rows
                    and (c not in applied["channels"] or c in before["channels"])]
        channels.extend(c for c in before["channels"] if c not in applied["channels"] and c not in channels
                        and c["from"] in rows and c["to"] in rows)
        return {"units_by_id": rows, "channels": channels}


def _sync_spec(sp, ledger):
    sp.usd = sp.charter.budget.usd = ledger.budget_usd
    sp.turns = sp.charter.budget.turns = ledger.budget_turns


def _move_share(unit, hold, sp, usd, turns):
    """Change a unit's share: its live carve when it is running, otherwise the share it will start with."""
    if unit is not None and hold is not None:
        with unit.ledger._lock:
            _shift_share(unit.ledger, hold, usd, turns)
            _sync_spec(sp, unit.ledger)
    else:
        if sp.usd is not None:
            sp.usd = sp.charter.budget.usd = round(sp.usd + usd, 6)
        if sp.turns is not None:
            sp.turns = sp.charter.budget.turns = sp.turns + turns
    if sp.share_usd is not None:
        sp.share_usd = round(sp.share_usd + usd, 6)


def _shift_share(ledger, hold, usd, turns):
    if hold["usd"] is not None:
        hold["usd"] = round(hold["usd"] + usd, 6)
        ledger.budget_usd = round(ledger.budget_usd + usd, 6)
    if hold["turns"] is not None:
        hold["turns"] += turns
        ledger.budget_turns += turns


def _release_split(tree, parent, sp):
    from kernel.child import unit_id_of
    uid = unit_id_of(parent, sp.cid)
    tree.extra.setdefault("retired_units", set()).add(uid)
    child = tree.live.get(uid)
    org = parent.org
    if org is not None:
        org.specs.pop(sp.cid, None)
        org.results.pop(sp.cid, None)
        org.completed.discard(sp.cid)
        org.merged.pop(sp.cid, None)
    table = table_of(parent)
    table.replace_rows({u: row for u, row in table.rows.items() if u != uid})
    if child is None:
        parent.ledger.release(_carve_key(sp))
        return
    with parent.ledger._lock, child.ledger._lock:
        hold = parent.ledger.reserved.get(_carve_key(sp))
        if hold is not None:
            _shift_share(child.ledger, hold, -max(0, child.ledger.left_usd() or 0),
                         -max(0, child.ledger.left_turns() or 0))


def _restore_tasks(d, old):
    tg = d.tg
    for tid in tg.tasks.keys() & old.tasks.keys():
        old.status[tid], old.info[tid] = tg.status[tid], tg.info[tid]
    d.tg = d.sched.tg = old
    old.save()


def _receive_tasks(d, rows):
    old = d.tg
    ids = {t.id for _, t in rows}
    if len(ids) != len(rows) or ids & old.tasks.keys():
        raise rs.PlanError("The destination already has a task with the same id.")
    tasks = [t.model_copy(update={"depends_on": [p for p in t.depends_on if p in ids]}) for _, t in rows]
    new = _taskgraph(d, [*old.plan.tasks, *tasks], old)
    for source, task in rows:
        new.status[task.id], new.info[task.id] = source.status[task.id], dict(source.info[task.id])
    new.save()

    def restore():
        for source, task in rows:
            if d.tg.status.get(task.id) == "done":
                source.status[task.id], source.info[task.id] = "done", d.tg.info[task.id]
        _restore_tasks(d, old)
    return restore


def _publish_registry(org, items, reason):
    reg = org.registry
    with reg._lock:
        reg.items = {i["name"]: copy.deepcopy(i) for i in items}
        reg.version += 1
        reg.write()
        data = reg.data()
    org.ctx.log.ours("registry_version", f"Registry v{reg.version}: {reason}"[:120],
                     version=reg.version, interfaces=reg.as_list(), reason=reason)
    for child in org.live.copy().values():
        if child.sandbox.work.exists():
            push_registry(child, data, f"Registry v{reg.version}: {reason}")
            _expect_files(child, {REGISTRY_FILE: data})


def _verified(ctx, offset):
    from log.events import read_events
    last = next((e for e in reversed(read_events(ctx.log.path)[offset:]) if e.unit_id == ctx.unit_id and
                 (e.type == "audit_verdict" or (e.type == "call_finished" and e.data.get("purpose") == "work"))), None)
    return last is not None and last.type == "audit_verdict" and bool(last.data.get("passed"))


def _checked_files(ctx, offset):
    from log.events import read_events
    return {p for e in read_events(ctx.log.path)[offset:]
            if e.unit_id == ctx.unit_id and e.task_id and e.type == "merge_done" for p in e.data.get("files", [])}


def _transient(rule, detail) -> bool:
    """A refusal because a unit was busy at that moment (a merge or copy-back, a running task, a
    checkpoint already open), not because the change is wrong."""
    return rule == "checkpoint" or (rule == "safe_change" and any(
        k in (detail or "") for k in ("is still running", "in progress", "while reaching its checkpoint")))


def submit(ctx, plan, *, decided_by=None, _retry=False, defer=True) -> bool:
    """Propose and apply one change. The next observation window may reverse it. A change refused only
    because a unit was busy is held and tried again at later polls (two health windows, at least a minute);
    `defer=False` (a mid-work divide, whose agent is waiting for the answer now): never held."""
    tree = tree_of(ctx)
    state = _state(tree)
    with state["lock"]:
        state["last_refusal"] = None
        ok = _submit(ctx, plan, decided_by=decided_by)
        refusal = state.get("last_refusal")
        if not ok and not _retry and defer and refusal and _transient(*refusal):
            state.setdefault("deferred", []).append(
                {"ctx": ctx, "plan": plan, "decided_by": decided_by, "since": time.monotonic()})
        return ok


RETRY_S = 0.5
EXERCISE_CAP = 4  # windows an observation waits for the new units to produce evidence
RETRY_MAX_S = 60.0  # a held change never pauses anyone while it waits


def _busy(tree, plan) -> bool:
    """A unit of the plan still has a task running or a merge in progress (checked without pausing)."""
    for uid in {plan.unit, *plan.affected}:
        live = tree.live.get(uid)
        d = getattr(live, "delegation", None)
        if d is not None and (d.sched.lanes or any(d.tg.status[t] in ("running", "checking", "rework")
                                                   for t in d.tg.tasks)):
            return True
        for lock in (getattr(d, "merge_lock", None), getattr(getattr(live, "org", None), "merge_lock", None)):
            if lock is not None and getattr(lock, "locked", lambda: False)():
                return True
    return False


def retry_deferred(ctx) -> None:
    """At a poll: try again each change that was refused only because a unit was busy."""
    tree = tree_of(ctx)
    state = _state(tree)
    with state["lock"]:
        items, state["deferred"] = state.get("deferred") or [], []
        for item in items:
            plan = item["plan"]
            if time.monotonic() - item["since"] > max(2 * _window(), RETRY_MAX_S):
                _checked(item["ctx"], plan, False, "expired", "The unit stayed busy for two health windows.")
                continue
            if tree.og is None or plan.unit not in tree.og.units:
                continue
            now = time.monotonic()
            if now - item.get("tried", 0) < RETRY_S or _busy(tree, plan):  # don't pause a unit to find out
                state["deferred"].append(item)
                continue
            item["tried"] = now
            if not submit(item["ctx"], plan, decided_by=item["decided_by"], _retry=True):
                refusal = state.get("last_refusal")
                if refusal and _transient(*refusal):
                    state["deferred"].append(item)


def _submit(ctx, plan, *, decided_by=None) -> bool:
    tree = tree_of(ctx)
    with _state(tree)["lock"]:
        plan = _current_plan(ctx, plan)
        ctx.log.ours("restructure_proposed", f"{plan.op}: {plan.reason}"[:120], unit_id=plan.unit,
                     plan_id=plan.id, op=plan.op, reason=plan.reason, plan=plan.as_dict())
        ok, rule, detail = validate(ctx, plan, decided_by=decided_by)
        state = _state(tree)
        if not ok:
            _checked(ctx, plan, ok, rule, detail)
            return False
        owner = decided_by or _owner(ctx, plan)
        change = None
        try:
            if plan.op == "split" and not plan.add:
                plan = _evaluate_split(ctx, plan)
            change = _Change(ctx, copy.deepcopy(plan), owner)
            change.prepare()
            _checked(ctx, plan, True, rule, detail)
            change.baseline = change.score()
            from log.events import read_events
            change.log_offset = len(read_events(ctx.log.path))
            with _paused(change.contexts(), plan.reason, change.shallow()):
                try:
                    if any(tree.live.get(uid) is not change.units.get(uid) for uid in change.ids):
                        raise rs.PlanError("An affected assignment changed while reaching its checkpoint.")
                    change.transfer()
                    change.registries()
                    change.before_graph = tree.og._snapshot()
                    change.previous_version = tree.og.structural_version
                    budgets = {uid: {"carved_usd": u.ledger.budget_usd, "spent_usd": u.ledger.spent_usd}
                               for uid, u in change.units.items() if uid in change.ids and uid not in plan.remove}
                    if plan.op in ("split", "promote"):  # its carve less what the new children reserved; spent apart
                        source = change.units[plan.unit].ledger
                        budgets[plan.unit]["carved_usd"] = round(
                            (source.budget_usd or 0.0) - sum(n["budget_usd"] for n in change.plan.add), 6)
                    rs.apply_to_graph(tree.og, change.plan, owner, registries=change.registry_updates.items(),
                                      budgets=budgets)
                    change.applied_graph = tree.og._snapshot()
                except BaseException:
                    change.reverse()
                    raise
        except (rs.PlanError, ValueError) as exc:
            _checked(ctx, plan, False, "safe_change", str(exc))
            return False
        change.due = time.monotonic() + _window()
        change.applied_at = time.time()
        plan = change.plan
        if change.baseline is not None:
            state["observation"] = change
        applied_at = time.time()
        if (oscillation := _optional_module("kernel.oscillation")) is not None:
            oscillation.record(ctx, plan, applied_at)
        ctx.log.ours("restructure_applied", f"{plan.op}: {plan.reason}"[:120], unit_id=plan.unit, op=plan.op,
                     plan_id=plan.id,
                     reason=plan.reason, approved_by=owner, version=tree.og.structural_version,
                     plan=plan.as_dict(), applied_at=applied_at)
        return True


# The Stage 5 diagnosis dispatcher uses this entry point.
protocol_submit = submit


def _checked(ctx, plan, ok, rule, detail):
    if not ok:
        _state(tree_of(ctx))["last_refusal"] = (rule, detail)
    # One line per stage (audit M1): decide logs "authority"; this is the protocol's overall verdict, after
    # the oscillation limits (checked first, so no human is asked about a change they would refuse).
    ctx.log.ours("restructure_checked", f"{plan.op}: {rule}"[:120], unit_id=plan.unit, op=plan.op, plan_id=plan.id,
                 stage="protocol", passed=ok, ok=ok, rule=rule, detail=detail, reason=plan.reason)


def observe(ctx, *, force=False) -> bool:
    """Take the next health sample. Return True if it made a rollback necessary."""
    retry_deferred(ctx)
    tree = tree_of(ctx)
    state = _state(tree)
    with state["lock"]:
        change = state.get("observation")
        if change is None or tree.og is None:
            return False
        if isinstance(change, dict):
            final = force and ctx.unit_id in (tree.root_id, change["plan"]["unit"])
            if not final and time.time() < change["due_at"]:
                return False
            change = state["observation"] = _Change.restore(ctx, change)
            change.due = time.monotonic()
        final = force and ctx.unit_id in (tree.root_id, change.plan.unit)
        if not final:
            if time.monotonic() < max(change.due, change.next_ready_check):
                return False
            change.next_ready_check = time.monotonic() + RETRY_S
            if not change.exercised():
                return False
        score = change.score(applied=True)
        if score is None or score <= change.baseline:
            state.pop("observation")
            checkpoint.release_retirements(tree, change.plan.remove)
            return False
        reason = f"health worsened from {change.baseline:g} to {score:g}"
        with _paused(change.contexts(), reason, change.shallow()):
            change.reverse()
            # Initial unfolding and routine runtime samples may be newer than the last structural
            # version. Restore the actual structure at the checkpoint, including those units.
            tree.og.restore(change.previous_version, reason, change.owner, snapshot=change.restored_graph())
        state.pop("observation")
        rolled_back_at = time.time()
        if (oscillation := _optional_module("kernel.oscillation")) is not None:
            oscillation.record(ctx, change.plan, rolled_back_at, rollback=True)
        ctx.log.ours("restructure_rolled_back", reason, unit_id=change.plan.unit, op=change.plan.op,
                     plan_id=change.plan.id, plan=change.plan.as_dict(), rolled_back_at=rolled_back_at,
                     reason=reason, previous=change.baseline, score=score, version=tree.og.structural_version,
                     discarded=sorted(set(change.discarded)))
        return True


def pending_specs(ctx, org):
    """Hand the prepared split to the existing unfolding scheduler."""
    state = _state(tree_of(ctx))
    with state["lock"]:
        assignment = state["pending"].pop(ctx.unit_id, None)
    if assignment is None:
        return []
    specs, items = assignment
    if org.registry is None:
        org.registry = Registry(items, ctx.run_dir / REGISTRY_FILE)
    return specs


def attach_tasks(ctx, charter):
    """Build a normal delegation for tasks moved into a unit without a task graph."""
    state = _state(tree_of(ctx))
    from kernel.delegate import Delegation
    from kernel.unit_runner import _audit
    with state["lock"]:
        if ctx.unit_id not in state["tasks"] or ctx.delegation is not None:
            return None
        rows = state["tasks"][ctx.unit_id]
        tg = TaskGraph(TaskPlan(tasks=[], interfaces=[], layout="Existing workspace"), ctx.run_dir / "taskgraph.json")
        ctx.delegation = Delegation(ctx, charter, tg, _audit)
        _receive_tasks(ctx.delegation, rows)
        state["tasks"].pop(ctx.unit_id)
        return ctx.delegation


def run_pending(ctx, charter):
    """At the next audit boundary, run work moved into an execute-mode unit."""
    tree = tree_of(ctx)
    state = _state(tree)
    checkpoint.wait_for_call(ctx)
    if delegation := attach_tasks(ctx, charter):
        delegation.run_queue()
    saved = ctx.checkpoint.get("unfold") if ctx.checkpoint.get("restructure_unfold") else None
    saved = saved if ctx.org is None else None  # a resumed restructure unfolding, rebuilt once
    if saved or ctx.unit_id in state["pending"]:
        from concurrent.futures import ThreadPoolExecutor
        from kernel.guard import EscapeWatch
        from kernel.mode import Decision
        from kernel.org import Unfolding
        from kernel.unit import UnitStatus
        from kernel.unit_runner import UnitStop, _audit
        org = ctx.org
        if org is None:  # an execute unit becomes an unfolding (S4 resplit may also hit a live one)
            org = ctx.org = Unfolding(ctx, charter, Decision("unfold", "restructure", [], {}, "unfold"), _audit)
        specs = org._restore(saved) if saved else pending_specs(ctx, org)
        ctx.checkpoint["restructure_unfold"] = True
        if getattr(org, "watch", None) is None:
            kernel_files = {REGISTRY_FILE: org.registry.matches_file}
            if ctx.parent_unit_id is None:
                kernel_files["functions.json"] = table_of(ctx).matches_file
            if org.og.path is not None and org.og.path.parent == ctx.run_dir:
                kernel_files["orggraph.json"] = org.og.matches_file
            if ctx.delegation is not None:
                org.watch = ctx.delegation.watch
                with org.watch.lock:
                    org.watch.kernel_files.update(kernel_files)
                    org.watch.skip += ("children/",)
                    org.watch.run_files = {p: b for p, b in org.watch.run_files.items()
                                           if p not in kernel_files and not p.startswith("children/")}
            else:
                org.watch = EscapeWatch(ctx.sandbox.work, ctx.run_dir, ctx.log.path.parent, ctx.run_id,
                                        kernel_files, skip=("children/",))
            ctx.box_watch = None
            ctx.escalate = org.propose
        if ctx.slots is None:
            ctx.slots = threading.Semaphore(int(org.cfg["max_workers_total"]))
        with ThreadPoolExecutor(max_workers=max(1, len(specs))) as pool:
            if any(cid in org.specs for cid in org._run_children(specs, pool)):
                raise UnitStop(UnitStatus.failed, "a structural split's child failed")
        if ctx.delegation is not None and ctx.delegation.sched.unfinished():
            ctx.delegation.run_queue()
    return charter


def has_pending_split(ctx):
    return ctx.unit_id in _state(tree_of(ctx))["pending"]


def last_refusal(ctx):
    """(rule, detail) of the last refused change, or None."""
    return _state(tree_of(ctx)).get("last_refusal")


def promoted_specs(ctx) -> dict:
    """The children promoted from this unit's tasks and not yet reported: {task id: ChildSpec}."""
    state = _state(tree_of(ctx))
    with state["lock"]:
        return dict(state["promoted"].get(ctx.unit_id, {}))


def promotion_done(ctx, task_id) -> None:
    """The delegation has the promoted child's report: the assignment is settled."""
    state = _state(tree_of(ctx))
    with state["lock"]:
        mine = state["promoted"].get(ctx.unit_id, {})
        mine.pop(task_id, None)
        if not mine:
            state["promoted"].pop(ctx.unit_id, None)


def ensure_graph(ctx, owns=None):
    """The run's org graph, made for a unit that has not unfolded yet (a mid-work divide is its first
    structural change). A root, which holds its whole folder, records `owns` as its slice."""
    from kernel.org import run_graph
    tree = tree_of(ctx)
    with tree._lock:
        if tree.og is None:
            tree.og = run_graph(ctx)
    og = tree.og
    if ctx.unit_id not in og.units:
        og.add(ctx.unit_id, parent=ctx.parent_unit_id, depth=ctx.depth, title=ctx.unit_id, owns=list(ctx.owns or []))
    record = og.units[ctx.unit_id]
    fields = {"budget": {"carved_usd": ctx.ledger.budget_usd, "spent_usd": ctx.ledger.spent_usd}}
    if ctx.owns is None and owns:
        fields["owns"] = sorted({*record["owns"], *owns})
    og.update(ctx.unit_id, **fields)
    return og


def watch_children(ctx, watch) -> None:
    """A unit that starts children keeps an escape watch on its run folder: the children's own folder and
    the run-wide records the kernel rewrites (the org graph, the functions table) are the kernel's."""
    kernel_files = {}
    if ctx.parent_unit_id is None:
        kernel_files["functions.json"] = table_of(ctx).matches_file
    og = tree_of(ctx).og
    if og is not None and og.path is not None and og.path.parent == ctx.run_dir:
        kernel_files["orggraph.json"] = og.matches_file
    with watch.lock:
        watch.kernel_files.update(kernel_files)
        if "children/" not in watch.skip:
            watch.skip += ("children/",)
        watch.run_files = {p: b for p, b in watch.run_files.items()
                           if p not in kernel_files and not p.startswith("children/")}
