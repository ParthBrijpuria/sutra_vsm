"""Stage 3, step 1: a child unit. A normal Stage 2 unit (execute or delegate, never unfold)
made by its parent, with limits the kernel enforces, not prompt sentences:

  budget       carved from the parent's ledger (a reservation the parent can't spend); the
               child's own ledger can't go past it; what it doesn't spend goes back
  slice        the paths it owns: its workers' Edit rules cover only them, and at the end
               any change outside them (the registry included) is a guard block, nothing merged
  depth        may_unfold False: asking to unfold is a guard block (MAX_DEPTH = 1)
  cancel       it shares the parent's cancel flag: when the parent stops, its next call is refused
  reads        the parent reads its report, never its transcript

The child works in its own sandbox: a copy of the parent's work folder when it starts, plus
a read-only copy of the interface registry. The parent copies back its owned changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from kernel import charter as charter_mod, report as report_mod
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
    mode: str = "auto"  # execute | delegate | auto (Stage 2 rule); "unfold" is refused
    note: str | None = None  # a retry's or a fix round's instructions from the parent
    attempt: int = 1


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


def unit_id_of(parent: "Ctx", cid: str) -> str:
    return f"{parent.unit_id}.{cid}"


def carve(parent: "Ctx", spec: ChildSpec) -> tuple[dict | None, str | None]:
    """Reserve the child's budget in the parent's ledger. (held, None) or (None, why)."""
    held, refused = parent.ledger.reserve(f"carve:{spec.cid}#{spec.attempt}", spec.usd, spec.turns)
    if refused:
        return None, refused[1]
    parent.log.ours("budget_carved", f"{unit_id_of(parent, spec.cid)}: ${held['usd']} · {held['turns']} turns",
                    unit_id=unit_id_of(parent, spec.cid), usd=held["usd"], turns=held["turns"], attempt=spec.attempt)
    return held, None


def run_child(parent: "Ctx", spec: ChildSpec, registry: bytes | None = None, live: dict | None = None) -> ChildResult:
    """Run one child to its report. Always returns (a child's failure is the parent's to decide)."""
    from kernel.unit_runner import MAX_DEPTH, Ctx, NeedsHuman, UnitStop, after_charter
    uid = unit_id_of(parent, spec.cid)
    if parent.depth >= MAX_DEPTH:  # the kernel's depth limit, whatever the caller asks
        parent.log.ours("guard_blocked", f"depth: {parent.unit_id} may not create children", kind="depth",
                        reason=f"a unit at depth {parent.depth} can't create children (limit {MAX_DEPTH})")
        raise UnitStop(UnitStatus.guard_blocked, f"depth limit: {parent.unit_id} may not create children")
    held, why = carve(parent, spec)
    if held is None:
        rep = {"unit_id": uid, "status": UnitStatus.over_budget.value, "open_issues": [why]}
        return ChildResult(spec.cid, uid, UnitStatus.over_budget, why, rep)
    ledger = Ledger(budget_usd=held["usd"], budget_turns=held["turns"], budget_s=parent.ledger.left_s())
    box = LocalSandbox(f"{parent.run_id}/children/{spec.cid}-{spec.attempt}", limits=parent.sandbox.limits)
    run_dir = parent.run_dir / "children" / f"{spec.cid}" / f"attempt-{spec.attempt}"
    run_dir.mkdir(parents=True, exist_ok=True)
    log = (getattr(parent.log, "root", None) or parent.log).for_unit(uid, parent.unit_id)
    goal = spec.charter.goal
    ctx = Ctx(task=parent.task, run_id=parent.run_id, unit_id=uid, log=log, sandbox=box, ledger=ledger,
              guard=parent.guard, run_dir=run_dir,
              options={**parent.options, "goal": goal, "mode": spec.mode, "plant_gap": False},
              engines=parent.engines, gate=parent.gate, depth=parent.depth + 1, parent_unit_id=parent.unit_id,
              owns=list(spec.owns), may_unfold=False, slots=parent.slots, cancel=parent.cancel,
              escalate=parent.escalate)
    if live is not None:
        live[spec.cid] = ctx  # the parent's commitments tracker reads progress and spend from it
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
        parent.log.ours("unit_created", f"{uid} · {spec.title} · owns {', '.join(spec.owns)}"[:120], unit_id=uid,
                        parent_unit_id=parent.unit_id, depth=ctx.depth, title=spec.title, owns=spec.owns,
                        charter=spec.charter.model_dump(), budget={"usd": held["usd"], "turns": held["turns"]},
                        attempt=spec.attempt, mode=spec.mode)
        log.ours("unit_started", f"{uid} · child of {parent.unit_id} · ${held['usd']} · {spec.title}"[:120],
                 unit_id=uid, parent_unit_id=parent.unit_id, depth=ctx.depth, goal=goal, budget=ledger.summary(),
                 owns=spec.owns, attempt=spec.attempt, max_rework=parent.task.limits.max_rework)
        (run_dir / "charter.json").write_text(json.dumps(spec.charter.model_dump(), indent=2), encoding="utf-8")
        log.ours("charter_set", f"{len(spec.charter.done_checks)} done checks · {spec.charter.transformation}"[:120],
                 charter=spec.charter.model_dump(), given_by=parent.unit_id)
        status, detail, passed, checks, findings, rounds, worker = after_charter(ctx, spec.charter)
    except NeedsHuman as nh:  # a child can't ask the human mid-run: its parent decides
        status, detail = UnitStatus.failed, f"needs a human: {nh.questions[0]['question']}"[:300]
    except UnitStop as stop:
        status, detail = stop.status, stop.reason
    except Exception as e:  # noqa: BLE001  our bug: reported, never blamed on the child
        status, detail = UnitStatus.infra_error, f"kernel error in child: {e!r}"
        log.ours("infra_error", detail[:120], detail=detail)
    try:
        now = snapshot_files(box.work) if box.work.exists() else {}
        start = box.start_files
        viol = ownership_violations(start, now, spec.owns) if now else []
        if viol:
            log.ours("guard_blocked", f"slice ({uid}): {viol[0]}"[:120], kind="slice",
                     reason=f"{uid} changed files outside its slice", problems=viol)
            status, detail = UnitStatus.guard_blocked, f"changed files outside its slice: {', '.join(viol)[:200]}"
        elif status == UnitStatus.done:
            paths = {p for p in (*now, *start) if _owned(spec.owns, p)}
            changes = {p: now.get(p) for p in sorted(paths) if now.get(p) != start.get(p)}
        rep = report_mod.build(unit_id=uid, run_id=parent.run_id, status=status,
                               charter=spec.charter.model_dump(), checks=checks, findings=findings,
                               verdict_passed=passed, rounds=rounds, ledger=ledger.summary(), worker=worker,
                               questions=[], evidence={"events_log": str(parent.log.path)},
                               notes=[detail] if detail and status != UnitStatus.done else [],
                               delegation=ctx.delegation.summary() if ctx.delegation else None)
        rep["changed_files"] = sorted(changes)
        (run_dir / "report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
        log.ours("unit_report", f"{status.value} · ${ledger.spent_usd:.4f} of ${ledger.budget_usd}", report=rep)
        log.ours("unit_finished", status.value, status=status.value, detail=detail)
    finally:
        entry = parent.ledger.settle(f"carve:{spec.cid}#{spec.attempt}", "child", ledger.spent_usd, ledger.tokens,
                                     ledger.spent_turns)
        returned = round(ledger.budget_usd - ledger.spent_usd, 6) if ledger.budget_usd is not None else None
        parent.log.ours("budget_returned", f"{uid}: spent ${ledger.spent_usd:.4f}, returned ${returned}",
                        unit_id=uid, carved=ledger.budget_usd, spent=ledger.spent_usd, returned=returned,
                        spent_turns=ledger.spent_turns, ledger=entry)
        box.delete()
    done, total = progress(ctx)
    return ChildResult(spec.cid, uid, status, detail, rep, changes, start_owned, ledger.spent_usd,
                       (total, total) if status == UnitStatus.done else (done, total))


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
    org = getattr(parent, "org", None)
    return org.merge_lock if org is not None and hasattr(org, "merge_lock") else _NoLock()
