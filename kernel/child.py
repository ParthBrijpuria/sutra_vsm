"""Stage 3, step 1: a child unit. A full unit with the same tools as the root (one mode: its agent
chooses work_myself, hand_out, divide, ask_for_help or raise_alarm; kernel/choice.py), made by its
parent, with limits the kernel enforces, not prompt sentences:

  budget       carved from the parent's ledger (a reservation the parent can't spend); the
               child's own ledger can't go past it; what it doesn't spend goes back
  slice        the paths it owns: its workers' Edit rules cover only them, and at the end
               any change outside them (the registry included) is a guard block, nothing merged
  depth        Stage 4: the run tree's max_depth, units and live caps (kernel/tree.py); a child
               may unfold again only while depth < max_depth
  cancel       it shares the parent's cancel flag: when the parent stops, its next call is refused
  reads        the parent reads its report, never its transcript

The child works in its own sandbox: a copy of the parent's work folder when it starts, plus
a read-only copy of the interface registry. The parent copies back its owned changes.
"""

from __future__ import annotations

import json
from base64 import b64decode, b64encode
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from kernel import alarms, charter as charter_mod, report as report_mod, s5
from kernel.functions import allocation_allowed, guarded_interface_proposal, table_of
from kernel.guard import ownership_violations
from kernel.ledger import Ledger
from kernel.plan import covers
from kernel.unit import UnitStatus
from sandbox.manager import LocalSandbox, snapshot_files

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

REGISTRY_FILE = "interfaces/registry.json"


@dataclass
class ChildSpec:
    cid: str  # c1, c2, ...
    charter: charter_mod.Charter
    owns: list[str]
    usd: float | None
    turns: int | None
    title: str = ""
    mode: str = "auto"  # auto: the child's agent chooses its tool (kernel/choice.py), like any unit;
    # execute | delegate: a tool the parent forces (a narrowed retry); "unfold" past the depth limit is refused
    note: str | None = None  # a retry's or a fix round's instructions from the parent
    attempt: int = 1
    sources: list[str] = field(default_factory=list)  # its activities' quotes of the parent's goal
    seed: dict = field(default_factory=dict)  # a narrowed retry starts from the failed attempt's owned files
    share_usd: float | None = None  # its first carve: a retry never gets more (audit S5)
    prepaid: bool = False  # a structural split reserved this share at its checkpoint

    def checkpoint(self) -> dict:
        return {**vars(self), "charter": self.charter.model_dump(),
                "seed": {p: b64encode(b).decode("ascii") if b is not None else None for p, b in self.seed.items()}}

    @classmethod
    def restore(cls, saved: dict, clarifications: list[str]) -> ChildSpec:
        charter = charter_mod.Charter.model_validate(saved["charter"])
        charter.clarifications = list(clarifications)
        seed = {p: b64decode(b) if b is not None else None for p, b in saved.get("seed", {}).items()}
        return cls(**{**saved, "charter": charter, "seed": seed})


@dataclass
class ChildResult:
    cid: str
    unit_id: str
    status: UnitStatus
    detail: str | None
    report: dict
    changes: dict = field(default_factory=dict)  # owned path -> bytes | None (deleted), vs the child's start
    start: dict = field(default_factory=dict)  # the parent's files the child started from (owned ones)
    spent_usd: float = 0.0
    progress: tuple[int, int] = (0, 1)
    partial: dict = field(default_factory=dict)  # its owned changes even when it failed (a retry's seed)
    checks: list = field(default_factory=list)  # its last audit's code checks (which done checks failed)
    over_usd: float = 0.0  # what it spent past its carve (an engine overshoot), charged to the parent


def unit_id_of(parent: "Ctx", cid: str) -> str:
    return f"{parent.unit_id}.{cid}"


def carve(parent: "Ctx", spec: ChildSpec) -> tuple[dict | None, tuple[str, str] | None]:
    """Reserve the child's budget and return the guard kind and reason on refusal."""
    uid = unit_id_of(parent, spec.cid)
    if not allocation_allowed(parent, "budget_allocation", uid):
        return None, ("scope", f"{parent.unit_id} lacks authority to allocate the carve")
    key = f"carve:{spec.cid}#{spec.attempt}"
    with parent.ledger._lock:
        if spec.prepaid and key in parent.ledger.reserved:
            spec.prepaid = False
            return dict(parent.ledger.reserved[key]), None
    held, refused = parent.ledger.reserve(key, spec.usd, spec.turns)
    if refused:
        return None, refused
    parent.log.ours("budget_carved", f"{unit_id_of(parent, spec.cid)}: ${held['usd']} · {held['turns']} turns",
                    unit_id=unit_id_of(parent, spec.cid), usd=held["usd"], turns=held["turns"], attempt=spec.attempt)
    return held, None


def _words(text: str) -> list[str]:
    import re
    return re.findall(r"[a-z0-9_]+", text.lower())


def parent_charter(parent: "Ctx") -> charter_mod.Charter | None:
    org = getattr(parent, "org", None)
    if org is not None and getattr(org, "charter", None) is not None:
        return org.charter
    if parent.charter is not None:
        return parent.charter
    f = parent.run_dir / "charter.json"
    return charter_mod.Charter.model_validate_json(f.read_text(encoding="utf-8")) if f.is_file() else None


def charter_file_check(unit: "Ctx"):
    """A watch rule for the unit's run-folder charter.json: as it was when the watch started, or the
    live charter (a protocol re-charter rewrites it); nothing else."""
    f0 = unit.run_dir / "charter.json"
    start = f0.read_bytes() if f0.is_file() else None
    return lambda f: (f.read_bytes() if f.is_file() else None) == start or charter_file_matches(unit, f)


def charter_file_matches(unit: "Ctx", f) -> bool:
    import json
    org = getattr(unit, "org", None)
    current = getattr(org, "charter", None) or unit.charter
    try:
        return current is not None and json.loads(f.read_text(encoding="utf-8")) == json.loads(current.model_dump_json())
    except (OSError, ValueError):
        return False


def limit_problems(parent: "Ctx", spec: ChildSpec, live: dict | None) -> list[str]:
    """The kernel's own check of the unfold hard limits, before any money moves (audit B2).
    The evaluator scores candidates with the same limits; this makes them limits."""
    from kernel import mode as mode_mod
    cfg = {"min_child_usd": 0.5, "max_children": 4, "max_source_cover": 0.9, **mode_mod.unfold_config()}
    pc = parent_charter(parent)
    if pc is None:
        return ["no parent charter to check the child against"]
    out = []
    mine = {d.id for d in spec.charter.done_checks}
    theirs = {d.id for d in pc.done_checks}
    if not mine or not mine < theirs:  # a proper, non-empty part of the parent's done checks
        out.append(f"done checks {sorted(mine) or 'none'} aren't a proper part of the parent's {sorted(theirs)}")
    if not spec.sources:
        out.append("no source traces")
    else:
        bad = [s for s in spec.sources if not charter_mod.is_grounded(s, [pc.goal])]
        if bad:
            out.append(f"source trace isn't in the parent's goal: {bad[0][:80]!r}")
        goal = set(_words(pc.goal))
        cover = len(goal & {w for s in spec.sources for w in _words(s)}) / max(1, len(goal))
        if cover > cfg["max_source_cover"]:
            out.append(f"its source traces cover {cover:.0%} of the parent's goal (max {cfg['max_source_cover']:.0%})"
                       ": not strictly smaller")
    if spec.usd is not None and spec.usd < cfg["min_child_usd"] - 1e-9:
        out.append(f"budget ${spec.usd} is below the minimum per child ${cfg['min_child_usd']}")
    others = sorted(c for c in (live or {}) if c != spec.cid)
    if len(others) >= cfg["max_children"]:
        out.append(f"{len(others)} children already running (max {cfg['max_children']})")
    if any(covers(o, REGISTRY_FILE) for o in spec.owns):
        out.append(f"its paths include the registry {REGISTRY_FILE}")
    if parent.owns is not None:  # Stage 4: a nested unit splits only its parent's own slice
        outside = [o for o in spec.owns if not _owned(parent.owns, o)]
        if outside:
            out.append(f"its paths {outside[:3]} are outside its parent's slice {parent.owns}")
    return out


def push_registry(child: "Ctx", data: bytes, note: str) -> None:
    """A new registry version reaches a running child: its copy, its watches and its next call (S2)."""
    box = child.sandbox
    watches = [w for w in (child.box_watch, getattr(child.delegation, "watch", None),
                           getattr(getattr(child, "org", None), "watch", None)) if w is not None]
    locks = [w.lock for w in watches]
    for lk in locks:
        lk.acquire()
    try:
        f = box.work / REGISTRY_FILE
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
        box.start_files[REGISTRY_FILE] = data  # the slice check compares against this
        for w in watches:
            w.merged({REGISTRY_FILE: data})
    finally:
        for lk in reversed(locks):
            lk.release()
    with child._lock:
        child.notes.append(note)


def run_child(parent: "Ctx", spec: ChildSpec, registry: bytes | None = None, live: dict | None = None) -> ChildResult:
    """Run one child to its report. Always returns (a child's failure is the parent's to decide)."""
    from kernel.guard import EscapeWatch
    from kernel import checkpoint, protocol
    from kernel.tree import CancelScope, tree_of
    from kernel.unit_runner import Ctx, NeedsHuman, UnitStop, _audit, _save_pause, _structure, after_charter
    uid = unit_id_of(parent, spec.cid)
    tree = tree_of(parent)
    checkpoint.wait_until_resumed(parent)
    if uid in tree.extra.get("retired_units", ()):
        return ChildResult(spec.cid, uid, UnitStatus.cancelled, "structural assignment retired", {})
    if parent.cancel.is_set() or parent.cancel.children_stopped.is_set():
        return ChildResult(spec.cid, uid, UnitStatus.cancelled, "parent stopped", {})
    if alarms.pending(parent):
        return ChildResult(spec.cid, uid, UnitStatus.needs_human, "run paused", {})
    grounded = s5.check_charter(parent, uid, spec.charter, spec.sources)
    if parent.depth + 1 > tree.max_depth:  # the kernel's depth limit, whatever the caller asks
        parent.log.ours("guard_blocked", f"depth: {parent.unit_id} may not create children", kind="depth",
                        unit_id=uid, reason=f"a unit at depth {parent.depth} can't create children "
                                            f"(max depth {tree.max_depth})")
        alarms.signal(parent, "unsafe_action", f"{uid} exceeds the depth limit", unit_id=uid,
                      action="child refused", refusal=True)
        raise UnitStop(UnitStatus.guard_blocked, f"depth limit: {parent.unit_id} may not create children")
    table = table_of(parent)
    if table.right(parent.unit_id, "creating_children") != "decide":
        why = f"{parent.unit_id} may not create children"
        parent.log.ours("guard_blocked", why, kind="scope", unit_id=uid, reason=why)
        rep = {"unit_id": uid, "status": UnitStatus.guard_blocked.value, "open_issues": [why]}
        return ChildResult(spec.cid, uid, UnitStatus.guard_blocked, why, rep)
    limits = limit_problems(parent, spec, live)
    if not grounded:
        limits.append("the child charter does not trace to the original goal")
    if limits:
        parent.log.ours("guard_blocked", f"limits ({uid}): {limits[0]}"[:120], kind="limits", unit_id=uid,
                        reason=f"{uid} breaks the unfold limits", problems=limits)
        why = "; ".join(limits)[:300]
        kind = "budget_exhausted" if all(problem.startswith("budget $") for problem in limits) else "unsafe_action"
        alarms.signal(parent, kind, why, unit_id=uid, action="child refused", refusal=True)
        rep = {"unit_id": uid, "status": UnitStatus.guard_blocked.value, "open_issues": limits}
        return ChildResult(spec.cid, uid, UnitStatus.guard_blocked, f"limits: {why}", rep)
    with tree._lock:
        already_admitted = uid in tree.units
        refused = tree.admit(parent.unit_id, uid, parent.depth + 1)
        if refused is None:
            held, uncarved = carve(parent, spec)
            if held is None and not already_admitted:
                tree.units.pop(uid)
    if refused:  # the run-wide unit caps (Stage 4)
        parent.log.ours("guard_blocked", f"{refused[0]} ({uid}): {refused[1]}"[:120], kind=refused[0], unit_id=uid,
                        reason=refused[1])
        alarms.signal(parent, "unsafe_action", refused[1], unit_id=uid, action="child refused", refusal=True)
        rep = {"unit_id": uid, "status": UnitStatus.guard_blocked.value, "open_issues": [refused[1]]}
        return ChildResult(spec.cid, uid, UnitStatus.guard_blocked, f"{refused[0]}: {refused[1]}", rep)
    if held is None:
        guard, why = uncarved
        denied = guard == "scope"
        if denied:
            parent.log.ours("guard_blocked", why, kind="scope", unit_id=uid, reason=why)
        kind = "unsafe_action" if denied else "budget_exhausted"
        alarms.signal(parent, kind, why, unit_id=uid, action="carve refused", refusal=True)
        status = UnitStatus.guard_blocked if denied else UnitStatus.budget_short  # a share it couldn't reserve, not an overspend
        rep = {"unit_id": uid, "status": status.value, "open_issues": [why]}
        return ChildResult(spec.cid, uid, status, why, rep)
    ledger = Ledger(budget_usd=held["usd"], budget_turns=held["turns"], budget_s=parent.ledger.left_s())
    import secrets  # not guessable from a sibling's own path (the real fix is per-child OS isolation)
    box = LocalSandbox(f"{parent.run_id}/children/{spec.cid}-{spec.attempt}-{secrets.token_hex(6)}",
                       limits=parent.sandbox.limits)
    run_dir = parent.run_dir / "children" / f"{spec.cid}" / f"attempt-{spec.attempt}"
    run_dir.mkdir(parents=True, exist_ok=True)
    log = (getattr(parent.log, "root", None) or parent.log).for_unit(uid, parent.unit_id)
    goal = spec.charter.goal
    ctx = Ctx(task=parent.task, run_id=parent.run_id, unit_id=uid, log=log, sandbox=box, ledger=ledger,
              guard=parent.guard, run_dir=run_dir,
              options={**parent.options, "goal": goal, "mode": spec.mode, "plant_gap": False},
              engines=parent.engines, gate=parent.gate, depth=parent.depth + 1, parent_unit_id=parent.unit_id,
              owns=list(spec.owns), may_unfold=parent.depth + 1 < tree.max_depth, slots=parent.slots,
              cancel=CancelScope(parent.cancel), tree=tree)
    if parent.escalate is not None:
        ctx.escalate = guarded_interface_proposal(ctx, parent.escalate)
    status, detail, passed, checks, findings, rounds, worker = UnitStatus.infra_error, None, None, [], [], 0, None
    changes: dict = {}
    start_owned: dict = {}
    rep: dict = {"unit_id": uid, "status": UnitStatus.infra_error.value}
    try:
        box.create()
        with parent_merge_lock(parent):
            box.setup(parent.sandbox.work)  # its start = the parent's work now
        if registry is not None:
            (box.work / REGISTRY_FILE).parent.mkdir(parents=True, exist_ok=True)
            (box.work / REGISTRY_FILE).write_bytes(registry)
            box.start_files = snapshot_files(box.work)
        start_owned = {p: b for p, b in box.start_files.items() if _owned(spec.owns, p)}
        if spec.seed:  # a narrowed retry: the failed attempt's owned files (they count as its changes)
            from kernel.s2 import apply
            apply(box.work, {p: b for p, b in spec.seed.items() if _owned(spec.owns, p)})
        with tree._lock:
            saved = tree.extra.get("paused_children", {}).pop(uid, None)
        if saved is not None:
            ctx.checkpoint = saved["checkpoint"]
            box.restore_work(run_dir.parent / f"attempt-{saved['attempt']}" / "paused_work")
        ctx.clarifications = list(parent.clarifications)
        ctx.box_watch = EscapeWatch(box.work, run_dir, parent.log.path.parent, parent.run_id, skip=("",))
        ctx.ws = box.base / "ws"
        parent.log.ours("unit_created", f"{uid} · {spec.title} · owns {', '.join(spec.owns)}"[:120], unit_id=uid,
                        parent_unit_id=parent.unit_id, depth=ctx.depth, path=tree.path(uid), title=spec.title,
                        owns=spec.owns,
                        charter=spec.charter.model_dump(), budget={"usd": held["usd"], "turns": held["turns"]},
                        attempt=spec.attempt, mode=spec.mode)
        log.ours("unit_started", f"{uid} · child of {parent.unit_id} · ${held['usd']} · {spec.title}"[:120],
                 unit_id=uid, parent_unit_id=parent.unit_id, depth=ctx.depth, goal=goal, budget=ledger.summary(),
                 owns=spec.owns, attempt=spec.attempt, max_rework=parent.task.limits.max_rework)
        (run_dir / "charter.json").write_text(json.dumps(spec.charter.model_dump(), indent=2), encoding="utf-8")
        log.ours("charter_set", f"{len(spec.charter.done_checks)} done checks · {spec.charter.transformation}"[:120],
                 charter=spec.charter.model_dump(), given_by=parent.unit_id)
        if uid not in table.rows:
            table.add_unit(uid, parent.unit_id, spec.charter, ctx.depth, ctx.may_unfold)
        tree.started(ctx)
        if live is not None:
            live[spec.cid] = ctx
        status, detail, passed, checks, findings, rounds, worker = after_charter(ctx, spec.charter)
        # Audit feedback can split this assignment after its last scheduled audit.
        if status in (UnitStatus.done, UnitStatus.failed) and protocol.has_pending_split(ctx):
            rounds += 1
            passed, checks, findings = _audit(ctx, spec.charter, rounds)
            status = UnitStatus.done if passed else UnitStatus.failed
            detail = None if passed else "the split assignment did not pass its audit"
    except NeedsHuman as nh:  # a child can't ask the human mid-run: its parent decides
        if alarms.pending(ctx):
            status, detail = UnitStatus.needs_human, "run paused"
        else:
            status, detail = UnitStatus.failed, f"needs a human: {nh.questions[0]['question']}"[:300]
    except UnitStop as stop:
        status, detail = stop.status, stop.reason
    except Exception as e:  # noqa: BLE001  our bug: reported, never blamed on the child
        status, detail = UnitStatus.infra_error, f"kernel error in child: {e!r}"
        log.ours("infra_error", detail[:120], detail=detail)
    checkpoint.wait_until_resumed(ctx)
    partial: dict = {}
    try:
        if status == UnitStatus.needs_human and (ctx.org is not None or ctx.delegation is not None):
            _save_pause(ctx)
            with tree._lock:
                tree.extra.setdefault("paused_children", {})[uid] = {"attempt": spec.attempt,
                                                                      "checkpoint": ctx.checkpoint}
        now = snapshot_files(box.work) if box.work.exists() else {}
        start = box.start_files
        start_owned = {p: b for p, b in start.items() if _owned(spec.owns, p)}
        escaped = None
        if now and ctx.box_watch is not None and status != UnitStatus.guard_blocked:
            try:  # after `now`: a write that lands in between is caught too (a false alarm at worst)
                ctx.check_box("at the end")
            except UnitStop as stop:
                escaped = stop.reason
        viol = ownership_violations(start, now, spec.owns) if now else []
        if escaped:
            status, detail = UnitStatus.guard_blocked, escaped
        elif viol:
            log.ours("guard_blocked", f"slice ({uid}): {viol[0]}"[:120], kind="slice",
                     reason=f"{uid} changed files outside its slice", problems=viol)
            status, detail = UnitStatus.guard_blocked, f"changed files outside its slice: {', '.join(viol)[:200]}"
            alarms.signal(ctx, "unsafe_action", detail, action="blocked")
        elif status != UnitStatus.guard_blocked:
            paths = {p for p in (*now, *start) if _owned(spec.owns, p)}
            owned_diff = {p: now.get(p) for p in sorted(paths) if now.get(p) != start.get(p)}
            if status == UnitStatus.done:
                changes = owned_diff
            else:
                partial = owned_diff
        rep = report_mod.build(unit_id=uid, run_id=parent.run_id, status=status,
                               charter=spec.charter.model_dump(), checks=checks, findings=findings,
                               verdict_passed=passed, rounds=rounds, ledger=ledger.summary(), worker=worker,
                               questions=[], evidence={"events_log": str(parent.log.path)},
                               notes=[detail] if detail and status != UnitStatus.done else [],
                               delegation=ctx.delegation.summary() if ctx.delegation else None,
                               structure=_structure(ctx) if ctx.org is not None else None)
        rep["changed_files"] = sorted(changes)
        (run_dir / "report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
        log.ours("unit_report", f"{status.value} · ${ledger.spent_usd:.4f} of ${ledger.budget_usd}", report=rep)
        log.ours("unit_finished", status.value, status=status.value, detail=detail)
    finally:
        tree.finished(uid)
        entry = parent.ledger.settle(f"carve:{spec.cid}#{spec.attempt}", "child", ledger.spent_usd, ledger.tokens,
                                     ledger.spent_turns)
        over = round(max(0.0, ledger.spent_usd - ledger.budget_usd), 6) if ledger.budget_usd is not None else 0.0
        returned = round(max(0.0, ledger.budget_usd - ledger.spent_usd), 6) if ledger.budget_usd is not None else None
        parent.log.ours("budget_returned", f"{uid}: spent ${ledger.spent_usd:.4f}, returned ${returned}"
                        + (f", over its carve by ${over}" if over else ""),
                        unit_id=uid, carved=ledger.budget_usd, spent=ledger.spent_usd, returned=returned,
                        over_usd=over, spent_turns=ledger.spent_turns, ledger=entry)
        if over:  # an engine went past its cap: the parent's reserve pays; if that is gone, everything stops
            left = parent.ledger.left_usd()
            out = left is not None and left < 0
            parent.log.ours("over_carve", f"{uid} overshot its carve by ${over}: charged to the parent's reserve"
                            + (" · reserve exhausted: stopping the run" if out else f" (${left} left)"),
                            unit_id=uid, over_usd=over, parent_left_usd=left, stopped=out)
            alarms.signal(ctx, "budget_exhausted", f"Overshot the carve by ${over:.4f}",
                          action="run stopped" if out else "overshoot charged to parent")
            if out:
                parent.log.ours("guard_blocked", f"budget: the parent's reserve is spent (${left})", kind="budget",
                                reason="a child's overshoot used up the parent's reserve: every unit stops")
                tree.cancel_all(parent.unit_id, f"{uid} overshot and the reserve of {parent.unit_id} is spent")
        box.delete()
    done, total = progress(ctx)
    return ChildResult(spec.cid, uid, status, detail, rep, changes, start_owned, ledger.spent_usd,
                       (total, total) if status == UnitStatus.done else (done, total), partial, checks, over)


def progress(ctx: "Ctx") -> tuple[int, int]:
    """(done, total) for the commitments tracker: tasks for a delegating child, 0/1 then 1/1 otherwise."""
    d = ctx.delegation
    if d is not None:
        order = d.tg.order()
        return sum(1 for t in order if d.tg.status[t] == "done"), len(order)
    return 0, 1


def _owned(owns: list[str], path: str) -> bool:
    return any(covers(o, path) for o in owns)


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def parent_merge_lock(parent: "Ctx"):
    """What guards the parent's work folder while a child copies it: its unfolding's merge lock, or (a task
    promoted to a child unit, kernel/midwork.py) its delegation's."""
    for owner in (getattr(parent, "org", None), getattr(parent, "delegation", None)):
        if owner is not None and hasattr(owner, "merge_lock"):
            return owner.merge_lock
    return _NoLock()
