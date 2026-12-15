"""Stage 5, step 1: the operation API. Each operation returns a PLAN (what moves where) computed
from a copy of the org graph, with no side effects. Step 5's safe change protocol is the only
code that applies a plan (`apply_to_graph` is its org-graph part).

  split(unit)            the unit becomes a parent; its remaining work moves to new children
  merge(a, b | parent)   a folds into b (a sibling) or into its parent; its work and money move
  recharter(unit, ch)    the unit's charter is replaced (S5 checks it against the original goal)
  reassign(item, a, b)   one task/activity, with its file ownership, moves from a to b
  adjust_rights(u, f, l) a functions-table row changes (decide | propose | never)
  promote(unit, task)    one-mode mid-work divide: a task of the unit's delegation becomes a child unit
                         (the task's owns, done checks and remaining share; its partial files seed it)
"""

from __future__ import annotations

import copy
import math
from dataclasses import asdict, dataclass, field
from uuid import uuid4

from kernel.plan import covers, overlap

OPS = ("split", "merge", "recharter", "reassign", "adjust_rights", "promote")
LEVELS = ("decide", "propose", "never")


@dataclass
class Plan:
    op: str
    unit: str                      # the unit the change is about
    reason: str = ""
    moves: list[dict] = field(default_factory=list)   # {kind, item, from, to}; kind: owns|activity|done_check|task|budget
    add: list[dict] = field(default_factory=list)     # new units: {unit_id, parent, depth, title, owns, activities, done_checks, budget_usd}
    remove: list[str] = field(default_factory=list)   # units that stop existing
    charter: dict | None = None                       # recharter: the new charter
    rights: dict | None = None                        # adjust_rights: {function, from, to}
    affected: list[str] = field(default_factory=list)  # units to pause while it is applied
    interfaces: list[dict] = field(default_factory=list)  # a split's new sibling registry
    target: str | None = None  # merge survivor, including when there is nothing to transfer
    id: str = field(default_factory=lambda: uuid4().hex[:10])  # ties signal → diagnosis → checks → applied/rolled back

    def as_dict(self) -> dict:
        return asdict(self)

    def budget_moved(self) -> float:
        return round(sum(m["item"] for m in self.moves if m["kind"] == "budget"), 6)


class PlanError(ValueError):
    pass


def _units(graph: dict) -> dict[str, dict]:
    return {u["unit_id"]: copy.deepcopy(u) for u in graph["units"]}


def _need(units: dict, *ids: str) -> None:
    for uid in ids:
        if uid not in units:
            raise PlanError(f"unknown unit {uid}")


def _left(u: dict) -> float:
    b = u.get("budget") or {}
    return round(max(0.0, (b.get("carved_usd") or 0.0) - (b.get("spent_usd") or 0.0)), 6)


def split(graph: dict, unit: str, groups: list[dict] | None = None, reason: str = "") -> Plan:
    """`groups`: [{cid, title, owns, activities, done_checks, budget_usd}] (from the unfold evaluator on the
    unit's current slice). Done work stays with the unit; what each group names moves to a new child."""
    units = _units(graph)
    _need(units, unit)
    if groups is None:
        return Plan("split", unit, reason, affected=[unit])  # the protocol runs the evaluator
    if len(groups) < 2:
        raise PlanError("a split needs at least two groups")
    u = units[unit]
    owned = set(u["owns"])
    plan = Plan("split", unit, reason, affected=[unit])
    total = 0.0
    seen = set()
    for g in groups:
        uid = f"{unit}.{g['cid']}"
        if uid in units or uid in seen:
            raise PlanError(f"{uid} already exists")
        seen.add(uid)
        stray = [p for p in g["owns"] if not any(covers(scope, p) for scope in owned)]
        if stray:
            raise PlanError(f"{uid} would own {stray[0]}, which {unit} doesn't own")
        budget = g.get("budget_usd") or 0.0
        if not math.isfinite(budget) or budget < 0:
            raise PlanError(f"{uid} needs a finite nonnegative budget")
        total += budget
        plan.add.append({"unit_id": uid, "parent": unit, "depth": u["depth"] + 1, "title": g.get("title") or g["cid"],
                         "owns": list(g["owns"]), "activities": list(g.get("activities") or []),
                         "done_checks": list(g.get("done_checks") or []), "budget_usd": budget,
                         **{k: copy.deepcopy(g[k]) for k in ("charter", "sources") if k in g}})
        for kind, key in (("owns", "owns"), ("activity", "activities"), ("done_check", "done_checks"), ("task", "tasks")):
            plan.moves += [{"kind": kind, "item": x, "from": unit, "to": uid} for x in g.get(key) or []]
        if g.get("budget_usd"):
            plan.moves.append({"kind": "budget", "item": g["budget_usd"], "from": unit, "to": uid})
    if total > _left(u) + 1e-9:
        raise PlanError(f"the groups need ${total:.4f}; {unit} has ${_left(u):.4f} left")
    return plan


def merge(graph: dict, a: str, b: str | None = None, reason: str = "") -> Plan:
    """Fold `a` into `b` (a sibling), or into its parent when `b` is None. `a`'s ownership,
    activities, done checks and remaining money move to the survivor; `a` stops existing."""
    units = _units(graph)
    _need(units, a)
    into = b or units[a]["parent"]
    if into is None:
        raise PlanError("the root can't be merged")
    if into == a:
        raise PlanError("merge needs two different units")
    _need(units, into)
    if into != units[a]["parent"] and units[a]["parent"] != units[into]["parent"]:
        raise PlanError(f"{a} and {b} aren't siblings")
    if any(u["parent"] == a for u in units.values()):
        raise PlanError(f"{a} has children; merge them first")
    u = units[a]
    plan = Plan("merge", a, reason, remove=[a], affected=sorted({a, into}), target=into)
    for kind, key in (("owns", "owns"), ("activity", "activities"), ("done_check", "done_checks")):
        plan.moves += [{"kind": kind, "item": x, "from": a, "to": into} for x in u.get(key) or []]
    if _left(u):
        plan.moves.append({"kind": "budget", "item": _left(u), "from": a, "to": into})
    return plan


def recharter(graph: dict, unit: str, charter: dict, reason: str = "") -> Plan:
    units = _units(graph)
    _need(units, unit)
    if not isinstance(charter, dict) or not charter.get("goal"):
        raise PlanError("a new charter needs a goal")
    return Plan("recharter", unit, reason, charter=copy.deepcopy(charter), affected=[unit])


def reassign(graph: dict, item: str, kind: str, frm: str, to: str, owns: list[str] | None = None,
             reason: str = "", done_checks: list[str] | None = None) -> Plan:
    """Move one task or activity (and the files it owns) from `frm` to `to`. An activity also takes its
    done checks (`done_checks`, or what the protocol reads from the activity graph) and, when applied, the
    matching pro-rata share of `frm`'s money."""
    units = _units(graph)
    _need(units, frm, to)
    if kind not in ("task", "activity"):
        raise PlanError(f"can't reassign a {kind}")
    if frm == to:
        raise PlanError("reassign needs two different units")
    _check_reassignment(units, frm, to, owns or [])
    if kind == "activity" and item not in units[frm]["activities"]:
        raise PlanError(f"{frm} doesn't have activity {item}")
    plan = Plan("reassign", frm, reason, affected=sorted({frm, to}))
    plan.moves.append({"kind": kind, "item": item, "from": frm, "to": to})
    plan.moves += [{"kind": "owns", "item": p, "from": frm, "to": to} for p in owns or []]
    if kind == "activity":
        stray = [d for d in done_checks or [] if d not in units[frm].get("done_checks", ())]
        if stray:
            raise PlanError(f"{frm} doesn't have done check {stray[0]}")
        plan.moves += [{"kind": "done_check", "item": d, "from": frm, "to": to} for d in done_checks or []]
    return plan


def _check_reassignment(units: dict, frm: str, to: str, paths: list[str]) -> None:
    _need(units, frm, to)
    parent = units[frm]["parent"]
    if parent is None or parent != units[to]["parent"]:
        raise PlanError(f"{frm} and {to} aren't siblings")
    for path in paths:
        if path not in units[frm]["owns"]:
            raise PlanError(f"{frm} doesn't own {path}")
        for uid, unit in units.items():
            if uid != frm and unit["parent"] == parent and any(overlap(path, p) for p in unit["owns"]):
                raise PlanError(f"{path} overlaps ownership already assigned to {uid}")


def adjust_rights(rows: dict, unit: str, function: str, level: str, reason: str = "") -> Plan:
    """`rows`: the functions table's rows ({unit_id: {parent, depth, rights}})."""
    if unit not in rows:
        raise PlanError(f"unknown unit {unit}")
    if level not in LEVELS:
        raise PlanError(f"level must be one of {LEVELS}")
    have = rows[unit]["rights"]
    if function not in have:
        raise PlanError(f"unknown function {function}")
    return Plan("adjust_rights", unit, reason, rights={"function": function, "from": have[function], "to": level},
                affected=[unit])


def promote(graph: dict, unit: str, task_id: str, *, title: str, owns: list[str], done_checks: list[str],
            budget_usd: float | None, turns: int | None = None, charter: dict | None = None,
            sources: list[str] | None = None, seed_files: list[str] | None = None, reason: str = "") -> Plan:
    """A running task of `unit`'s delegation becomes the child unit `<unit>.<task id, lower case>`: the task's
    owned paths, its done checks and what is left of its money share (its carve; None in a run without a money limit). The delegation keeps the
    task running until the child reports; the child's result merges back as the task's (kernel/delegate.py).
    `seed_files` names the task's partial files that seed the child (the bytes stay with the kernel)."""
    units = _units(graph)
    _need(units, unit)
    cid = task_id.lower()
    uid = f"{unit}.{cid}"
    if uid in units:
        raise PlanError(f"{uid} already exists")
    if not owns:
        raise PlanError(f"task {task_id} owns no files")
    owned = units[unit]["owns"]
    stray = [p for p in owns if owned and not any(covers(scope, p) for scope in owned)]
    if stray:
        raise PlanError(f"{uid} would own {stray[0]}, which {unit} doesn't own")
    if budget_usd is not None and (not math.isfinite(budget_usd) or budget_usd <= 0):
        raise PlanError(f"{uid} needs a positive budget")
    if budget_usd is not None and budget_usd > _left(units[unit]) + 1e-9:
        raise PlanError(f"{uid} needs ${budget_usd:.4f}; {unit} has ${_left(units[unit]):.4f} left")
    plan = Plan("promote", unit, reason, affected=[unit])
    plan.add.append({"unit_id": uid, "parent": unit, "depth": units[unit]["depth"] + 1, "title": title,
                     "owns": list(owns), "activities": [], "done_checks": list(done_checks), "budget_usd": budget_usd,
                     "turns": turns, "task": task_id, "seed_files": sorted(seed_files or []),
                     **({"charter": copy.deepcopy(charter)} if charter is not None else {}),
                     **({"sources": list(sources)} if sources is not None else {})})
    plan.moves.append({"kind": "task", "item": task_id, "from": unit, "to": uid})
    plan.moves += [{"kind": "owns", "item": p, "from": unit, "to": uid} for p in owns]
    plan.moves += [{"kind": "done_check", "item": d, "from": unit, "to": uid} for d in done_checks]
    if budget_usd is not None:  # a run without a money limit carves nothing
        plan.moves.append({"kind": "budget", "item": budget_usd, "from": unit, "to": uid})
    return plan


def apply_to_graph(og, plan: Plan, approved_by: str, *, registries=(), budgets=None) -> dict:
    """The org-graph part of applying a plan (called only by the safe change protocol)."""
    def mutate(g) -> None:
        if plan.add and plan.op == "split":
            g.units[plan.unit]["mode"] = "unfold"
        for n in plan.add:
            g.add(n["unit_id"], parent=n["parent"], depth=n["depth"], title=n["title"], owns=n["owns"],
                  done_checks=n["done_checks"], activities=n["activities"],
                  budget={"carved_usd": n["budget_usd"]})
            if plan.op == "promote":  # the UI draws it as the task it grew from
                g.units[n["unit_id"]].update(promoted_from=n["task"], mode="auto")
        for m in plan.moves:
            src, dst = g.units.get(m["from"]), g.units.get(m["to"])
            key = {"owns": "owns", "activity": "activities", "done_check": "done_checks", "task": "tasks"}.get(m["kind"])
            if key and src is not None and dst is not None and src is not dst:
                if m["item"] in src.get(key, ()):
                    src[key].remove(m["item"])
                if m["item"] not in dst.setdefault(key, []):
                    dst[key].append(m["item"])
            elif m["kind"] == "budget" and src is not None and dst is not None and plan.op in ("merge", "reassign"):
                dst["budget"]["carved_usd"] = round((dst["budget"].get("carved_usd") or 0.0) + m["item"], 6)
                src["budget"]["carved_usd"] = round((src["budget"].get("carved_usd") or 0.0) - m["item"], 6)
            elif m["kind"] == "budget" and src is not None and plan.op in ("split", "promote"):
                src["budget"]["carved_usd"] = round((src["budget"].get("carved_usd") or 0.0) - m["item"], 6)
        for uid in plan.remove:
            g.units[uid]["status"] = "merged"
            g.units.pop(uid)
            g.channels = [c for c in g.channels if uid not in (c["from"], c["to"])]
        if plan.op == "recharter":
            g.units[plan.unit]["charter_goal"] = (plan.charter or {}).get("goal", "")[:300]
            if "done_checks" in plan.charter:
                g.units[plan.unit]["done_checks"] = [check["id"] for check in plan.charter["done_checks"]]
        if plan.op == "adjust_rights":
            g.units[plan.unit].setdefault("rights", {})[plan.rights["function"]] = plan.rights["to"]
        for uid, budget in (budgets or {}).items():
            g.update(uid, budget=budget)
        for uid, items in registries:
            children = set(g.children(uid))
            g.channels = [c for c in g.channels if not (c["kind"].startswith("interface:") and
                                                        {c["from"], c["to"]} <= children)]
            for item in items:
                for user in item["users"]:
                    g.link(f"{uid}.{item['owner']}", f"{uid}.{user}", f"interface:{item['name']}")
    return og.apply(plan.op, plan.reason, approved_by, mutate)
