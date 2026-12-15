"""Stage 3: one level of unfolding, at the root unit.

decide_structure (step 4)   activity model -> drivers -> the evaluator (kernel/mode.py) -> unfold_decision
Unfolding (steps 5-7)       child charters, the interface registry, children in parallel, commitments,
                            integration, spot checks, the report's structure section
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from kernel import activities as act_mod, alarms, diagnosis, drivers as drv_mod, mode as mode_mod, report as report_mod, s4, s5
from kernel.functions import allocation_allowed, requires_quality_recheck

if TYPE_CHECKING:
    from kernel.charter import Charter
    from kernel.unit_runner import Ctx


def decide_structure(ctx: "Ctx", charter: "Charter", choice: mode_mod.Choice, *,
                     purpose: str | None = None, log: bool = True, prefetch: bool = True) -> mode_mod.Decision:
    """Execute, delegate or unfold, logged as unfold_decision with every candidate and number.
    Small jobs (the Stage 2 rule says execute) and forced execute/delegate skip the model calls.
    One mode: kernel/choice.py calls it with log=False (the evidence for the unit's own choice) and
    logs unfold_decision itself once the choice is settled; prefetch=False when no plan is wanted."""
    requested = choice.requested
    if requested in ("execute", "delegate") or (requested == "auto" and not choice.candidate):
        kind = requested if requested != "auto" else "execute"
        why = f"asked for {requested}" if requested != "auto" else f"{choice.reason}: no activity model needed"
        d = mode_mod.Decision(kind, why, [{"kind": kind, "name": kind, "children": [], "terms": {}, "net": 0.0,
                                           "rules": [{"rule": "Stage 2 rule" if requested == "auto" else "forced",
                                                      "passed": True, "detail": choice.reason}],
                                           "passed": True, "chosen": True}],
                              {**choice.inputs, "activity_model": False}, requested)
        if log:
            _log(ctx, d)
        return d
    budget = ctx.ledger.left_usd()  # before the speculative plan holds a share: the decision doesn't move
    if requested == "auto" and prefetch:  # speed (Stage 5): the planner runs while the activity model and labels run
        from kernel import delegate as delegate_mod
        delegate_mod.start_prefetch(ctx, charter)
    ag, why = act_mod.model(ctx, charter, purpose=purpose or "activities")
    if ag is None:
        kind = "delegate"  # a candidate without a usable activity model: Stage 2 decides (planner)
        d = mode_mod.Decision(kind, f"no valid activity model ({why}): the Stage 2 planner decides", [],
                              {**choice.inputs, "activity_model": False}, requested)
        if log:
            _log(ctx, d)
        return d
    rows, coupling = drv_mod.assess(ctx, ag, purpose=purpose or "drivers")
    from kernel.tree import tree_of
    tree = tree_of(ctx)
    d = mode_mod.evaluate(ag, rows, coupling, charter.model_dump(), budget, mode_mod.unfold_config(),
                          requested, ctx.task.limits.max_parallel, depth_left=tree.max_depth - ctx.depth,
                          units_left=tree.units_left(), owns=ctx.owns)
    d.inputs = {**choice.inputs, **d.inputs, "activity_model": True}
    d.ag, d.rows, d.coupling = ag, rows, coupling
    if log:
        _log(ctx, d)
    return d


def _log(ctx: "Ctx", d: mode_mod.Decision) -> None:
    ctx.log.ours("unfold_decision", f"{d.chosen}: {d.reason}"[:120], **d.as_event())


RENEGOTIATION_SCHEMA = {
    "title": "renegotiation",
    "type": "object",
    "properties": {"action": {"type": "string", "enum": ["extend", "trim", "none"]},
                   "usd": {"type": "number", "description": "extend: how much more money it needs"},
                   "drop_done_checks": {"type": "array", "items": {"type": "string"},
                                        "description": "trim: the done check ids it no longer has to deliver "
                                                       "(the parent takes them over)"},
                   "reason": {"type": "string"}},
    "required": ["action", "reason"],
}
# The tracker's and the failure rule's knobs (engines.yaml unfold: may override them).
COMMIT_DEFAULTS = {"poll_s": 2.0, "renegotiate_spend": 0.6, "renegotiate_drift": 0.4, "max_extend_frac": 0.5,
                   "stall_s": 600.0, "max_workers_total": 4, "child_retries": 1, "absorb_max_checks": 1}
PARENT = "parent"  # fix_targets' key for failures no child owns


def run_graph(ctx, saved=None):
    from kernel.orggraph import OrgGraph
    root_log = getattr(ctx.log, "root", None) or ctx.log
    return OrgGraph(ctx.unit_id, ctx.run_dir / "orggraph.json",
                    on_change=lambda v, data, meta=None: root_log.ours(
                        "orggraph_version", f"org graph v{v}" + (f" · {meta['op']}: {meta['reason']}"[:100]
                                                                 if meta else ""),
                        version=v, orggraph=data, **(meta or {})),
                    saved=saved)


class Unfolding:
    """One unfold run at the root: contracts first, children in parallel, the parent integrates.
    Decisions (merge, retry/absorb/fail, renegotiate, fix routing) all happen in the thread calling
    run(); child threads only run children (and send interface proposals up)."""

    def __init__(self, ctx: "Ctx", charter: "Charter", decision: mode_mod.Decision, audit_fn):
        import threading
        self.ctx, self.charter, self.decision, self.audit_fn = ctx, charter, decision, audit_fn
        self.cfg = {**COMMIT_DEFAULTS, **mode_mod.unfold_config()}
        self.merge_lock = threading.RLock()
        self.live: dict = {}  # cid -> the child's Ctx while it runs
        self.specs: dict = {}  # cid -> its latest ChildSpec
        self.results: dict = {}  # cid -> its latest ChildResult
        self.blocked: dict[str, list[alarms.Alarm]] = {}
        self.refused: dict[str, str] = {}
        self.merged: dict[str, set] = {}  # cid -> every path merged for it (all attempts)
        self.completed: set[str] = set()  # latest child result successfully merged
        self.renegotiated: set[str] = set()
        self.recheck: set[str] = set()  # children whose interface changed under them
        self.trimmed: dict[str, str] = {}  # done check id -> the child it was trimmed from
        self.absorbed: set[str] = set()  # failed children whose part the parent finished
        self.parent_paths: set[str] = set()
        self.merged_work: list[tuple[str, list[str], list[str]]] = []  # (merged uid, done checks, paths) to finish
        keeps = (decision.best or {}).get("parent_keeps") or {}
        self.held: set[str] = set(keeps.get("done_checks") or [])  # cross-cutting done checks the parent keeps
        self.held_paths: set[str] = set(keeps.get("paths") or []) | {"tests/parent/"}
        self.last_sample: dict = {}
        self.last_progress: dict = {}  # cid -> (done count, monotonic time it last changed): spend doesn't count
        self.registry = None
        self.escaped: str | None = None
        self.n = 0  # numbering for scratch copies
        self.audit_round = 0
        from kernel.tree import tree_of
        self.tree = tree_of(ctx)
        if self.tree.og is None:  # one org graph per run: a nested unfolding adds to it (Stage 4)
            self.tree.og = run_graph(ctx, ctx.checkpoint.get("unfold", {}).get("orggraph"))
        elif ctx.unit_id not in self.tree.og.units:
            self.tree.og.add(ctx.unit_id, parent=ctx.parent_unit_id, depth=ctx.depth, title=ctx.unit_id)
        self.og = self.tree.og

    def checkpoint(self) -> dict:
        if not self.specs:
            return {}
        # Unfinished attempts restart from the parent's merged workspace.
        specs = {cid: sp.checkpoint() for cid, sp in self.specs.items()}
        return {"decision": self.decision.as_event(), "orggraph": {**self.og.to_json(), "history": self.og.history}, "specs": specs,
                "registry": self.registry.as_list(), "registry_version": self.registry.version,
                "completed": {cid: next((bool(c["passed"]) for c in self.results[cid].report.get("checks", [])
                                         if c["name"] == "done_checks"), False) for cid in sorted(self.completed)},
                "merged": {cid: sorted(paths) for cid, paths in self.merged.items()},
                "absorbed": sorted(self.absorbed), "trimmed": self.trimmed,
                "renegotiated": sorted(self.renegotiated), "recheck": sorted(self.recheck),
                "audit_round": self.audit_round}

    def _restore(self, saved: dict) -> list:
        from kernel.child import ChildResult, ChildSpec, REGISTRY_FILE
        from kernel.contracts import Registry
        from kernel.unit import UnitStatus

        ctx = self.ctx
        self.registry = Registry(saved["registry"], ctx.run_dir / REGISTRY_FILE)
        self.registry.version = saved["registry_version"]
        self.registry.write()
        self.merged = {cid: set(paths) for cid, paths in saved["merged"].items()}
        self.absorbed, self.trimmed = set(saved["absorbed"]), saved["trimmed"]
        self.renegotiated, self.recheck = set(saved["renegotiated"]), set(saved["recheck"])
        self.audit_round = saved["audit_round"]
        todo = []
        for cid, spec in saved["specs"].items():
            sp = self.specs[cid] = ChildSpec.restore(spec, ctx.clarifications)
            if cid in saved["completed"]:
                self.completed.add(cid)
                checks = [{"name": "done_checks", "passed": saved["completed"][cid]}]
                self.results[cid] = ChildResult(cid, self.uid(cid), UnitStatus.done, None, {"checks": checks})
            elif cid not in self.absorbed:
                sp.attempt = self.og.units[self.uid(cid)]["attempts"] + 1
                todo.append(sp)
        return todo

    def uid(self, cid: str) -> str:
        return f"{self.ctx.unit_id}.{cid}"

    def stop_all(self) -> None:
        """Stop this unit's descendants and kill their in-flight processes."""
        self.tree.cancel_descendants(self.ctx, "the unit stopped")

    # -- step 5: contracts first -----------------------------------------------------------
    def _contracts(self) -> list:
        from kernel import contracts
        from kernel.child import REGISTRY_FILE
        ctx, best = self.ctx, self.decision.best
        children = [dict(c) for c in best["children"]]
        self.registry, why = contracts.make_registry(ctx, self.charter, children, self.decision.ag,
                                                     self.decision.coupling or {}, ctx.run_dir / REGISTRY_FILE)
        if self.registry is None:
            return [], why
        specs = contracts.build_charters(ctx, self.charter, children, self.decision.ag, self.registry)
        for sp, c in zip(specs, children):
            self.og.add(self.uid(sp.cid), parent=ctx.unit_id, depth=ctx.depth + 1, title=sp.title, owns=sp.owns,
                        done_checks=[d.id for d in sp.charter.done_checks], activities=c["activities"])
        # TASCOI (M3): an unfolding unit's actors are its child units, not one worker.
        self.charter.actors = [self.uid(sp.cid) for sp in specs]
        self.og.update(ctx.unit_id, actors=list(self.charter.actors))
        for i in self.registry.items.values():
            for u in i["users"]:
                self.og.link(self.uid(i["owner"]), self.uid(u), f"interface:{i['name']}")
        return specs, None

    # -- S2 upward: a child's proposal to change a shared interface --------------------------
    def propose(self, from_unit: str, task_id: str | None, proposal: dict) -> tuple[bool, str, dict | None]:
        """Code checks, then one parent call. Accepted: version bump; the siblings involved get the
        new registry pushed into their sandboxes, a note on their next call, and a re-check."""
        from kernel import s2
        from kernel.child import push_registry
        ctx, reg = self.ctx, self.registry
        name = (proposal or {}).get("interface", "")
        cid = from_unit.rsplit(".", 1)[-1]
        ctx.log.ours("interface_proposed", f"{from_unit} proposes a change to {name}: {proposal.get('change', '')}"[:120],
                     interface=name, proposal=proposal, from_unit=from_unit, task=task_id)
        with reg._lock:
            item = reg.items.get(name)
            party = item is not None and (item["owner"] == cid or cid in item["users"])
        if not party:
            why = f"{name} isn't a shared interface {cid} provides or uses"
            ctx.log.ours("interface_decided", f"parent: {name} REJECTED · {why}"[:120], interface=name, accept=False,
                         decision="rejected", reason=why, from_unit=from_unit, requeued=[])
            self._interface_feedback(cid, name, False, why, missing=item is None)
            return False, why, None
        iface = s2.Interface(name=name, kind=item["kind"], signature=item["signature"],
                             owner=item["owner"], notes=item.get("notes") or "")
        _call, res = ctx.call("decide", "parent", s2.decision_prompt(f"{from_unit}/{task_id}", proposal, iface,
                                                                       [item["owner"], *item["users"]]),
                              schema=s2.DECISION_SCHEMA, workdir=ctx.sandbox.work)
        d = res.structured if isinstance(res.structured, dict) else {}
        accept = bool(d.get("accept"))
        if accept:
            reg.change(name, d.get("signature"), d.get("notes"))
            ctx.log.ours("registry_version", f"registry v{reg.version} · {name} changed (from {from_unit})",
                         version=reg.version, interfaces=reg.as_list(), reason=f"accepted proposal from {from_unit}")
            others = [u for u in [item["owner"], *item["users"]] if u != cid]
            self.recheck |= set(others)
            now, data = reg.items[name], reg.data()
            pushed = []
            for u in others:
                live = self.live.get(u)
                if live is not None:
                    push_registry(live, data, f"Interface {name} changed (registry v{reg.version}, proposed by "
                                              f"{from_unit}): {now['signature']} | {now.get('notes', '')}. Re-check "
                                              "your part against it.")
                    pushed.append(self.uid(u))
            ctx.log.ours("interface_notified", f"{name} v{reg.version}: notified "
                                               f"{', '.join(self.uid(u) for u in others) or 'nobody'}"
                                               f"{' (pushed into ' + ', '.join(pushed) + ')' if pushed else ''}"[:120],
                         interface=name, version=reg.version, from_unit=from_unit,
                         units=[self.uid(u) for u in others], pushed=pushed)
        ctx.log.ours("interface_decided", f"parent: {name} {'ACCEPTED' if accept else 'REJECTED'} · "
                                          f"{d.get('reason') or ''}"[:120], interface=name, accept=accept,
                     decision="accepted" if accept else "rejected", reason=d.get("reason"), from_unit=from_unit,
                     requeued=[task_id] if task_id else [], interfaces_version=reg.version)
        self._interface_feedback(cid, name, accept, d.get("reason") or "", missing=False)
        return accept, d.get("reason") or "", reg.items[name] if accept else None

    def _interface_feedback(self, cid: str, name: str, accepted: bool, reason: str, *, missing: bool) -> None:
        child = self.live.get(cid)
        if child is not None:
            note = s4.interface_feedback(child, self.specs[cid].charter, name, accepted, reason, missing=missing)
            if note:
                with child._lock:
                    child.notes.append(note)

    # -- step 6: children in parallel ---------------------------------------------------------
    def _carve_shares(self, specs: list) -> None:
        from kernel.unit import UnitStatus
        from kernel.unit_runner import UnitStop
        if not allocation_allowed(self.ctx, "budget_allocation", self.ctx.unit_id):
            raise UnitStop(UnitStatus.guard_blocked, "unfold: no authority to allocate child budgets")
        led = self.ctx.ledger
        k = max(1, len(specs))
        usd, turns = led.left_usd(), led.left_turns()
        for sp in specs:
            sp.usd = round(usd * (1 - self.cfg["parent_reserve"]) / k, 4) if usd is not None else None
            if sp.usd is not None and sp.share_usd is not None:
                sp.usd = min(sp.usd, sp.share_usd)
            sp.turns = int(turns * (1 - self.cfg["parent_reserve"]) / k) if turns is not None else None
            if sp.share_usd is None:
                sp.share_usd = sp.usd
            sp.charter.budget.usd, sp.charter.budget.turns = sp.usd, sp.turns
        low = [sp for sp in specs if sp.usd is not None and sp.usd < self.cfg["min_child_usd"]]
        if low:  # the contract calls spent money since the evaluator checked: check again, before any carve
            self.ctx.log.ours("guard_blocked", f"limits: ${low[0].usd} per child is below the minimum "
                                               f"${self.cfg['min_child_usd']}", kind="limits",
                              reason="not enough money left after the contracts for the children's minimum")
            alarms.signal(self.ctx, "budget_exhausted", "not enough money for the children's minimum",
                          action="unfold refused")
            # A child's share can't be reserved, though the budget isn't spent: budget_short.
            from kernel.delegate import budget_stop
            needs = self.cfg["min_child_usd"] * k / (1 - self.cfg["parent_reserve"])
            raise budget_stop(led, f"unfold: ${low[0].usd} per child after the contracts is below the minimum "
                                   f"${self.cfg['min_child_usd']}: not enough budget left for a child's share "
                                   f"(usd: ${usd:.2f} left, needs ${needs:.2f})")

    def _submit(self, pool, sp):
        import time
        from kernel.child import run_child
        self.specs[sp.cid] = sp
        self.completed.discard(sp.cid)
        self.absorbed.discard(sp.cid)
        self.last_progress[sp.cid] = (-1, time.monotonic())
        carved = self.og.units[self.uid(sp.cid)]["budget"]["carved_usd"] or 0
        self.og.update(self.uid(sp.cid), status="running", attempts=sp.attempt, mode=sp.mode,
                       done_checks=[d.id for d in sp.charter.done_checks],
                       budget={"carved_usd": carved if sp.prepaid else round(carved + (sp.usd or 0), 6)})
        return pool.submit(run_child, self.ctx, sp, self.registry.data(), self.live)

    def _run_children(self, specs: list, pool) -> list:
        """Run these children; merge each as it finishes; a failed one: retry, absorb or fail (a
        code rule); renegotiate drift or a stall. Returns the cids that failed for good."""
        from concurrent.futures import FIRST_COMPLETED, wait
        from kernel import protocol
        from kernel.unit_runner import NeedsHuman
        futures = {self._submit(pool, sp): sp.cid for sp in specs}
        failed = []
        try:
            while True:
                alarms.check_pause(self.ctx)
                for sp in protocol.pending_specs(self.ctx, self):
                    futures[self._submit(pool, sp)] = sp.cid
                while self.merged_work:  # audit M4: a child merged into this unit leaves its work here
                    uid, dcs, paths = self.merged_work.pop(0)
                    self._parent_fix([f"done check {d}: {uid} was merged into this unit; finish it if it isn't done"
                                      for d in dcs], paths, why=f"merge {uid}")
                protocol.observe(self.ctx, force=not futures)
                if not futures:
                    break
                alarms.poll(self.ctx, self._handle_alarm)
                alarms.check_pause(self.ctx)
                s4.requirements(self.ctx, self.charter)
                done, _ = wait(futures, timeout=self.cfg["poll_s"], return_when=FIRST_COMPLETED)
                alarms.poll(self.ctx, self._handle_alarm)
                for f in sorted(done, key=lambda f: futures[f]):
                    retry = self._collect(futures.pop(f), f.result(), failed)
                    if retry is not None:
                        futures[self._submit(pool, retry)] = retry.cid
                self._commitments()
                diagnosis.poll(self.ctx)
        except NeedsHuman:
            for f in sorted(futures, key=lambda f: futures[f]):
                self._collect(futures[f], f.result(), failed)
            raise
        alarms.poll(self.ctx, self._handle_alarm)
        return failed

    def _collect(self, cid, result, failed):
        with self.merge_lock:
            self.live.pop(cid, None)
        if cid not in self.specs or self.uid(cid) not in self.og.units:
            return None  # a retiree's work and carve were handled at the structural checkpoint
        self._sample(cid, result)
        retry = self._handle(result)
        if retry is None and result.status.value != "done" and cid not in self.absorbed:
            failed.append(cid)
        for alarm in self.blocked.pop(cid, []):
            action = ("retry started" if retry is not None else
                      "parent repaired the failed work" if cid in self.absorbed else
                      "audited result merged" if result.status.value == "done" else "failed result refused")
            alarms.resolve(self.ctx, alarm, action)
        return retry

    def _handle_alarm(self, alarm: alarms.Alarm) -> bool:
        parent = self.ctx.unit_id
        prefix = parent + "."
        cid = alarm.unit_id[len(prefix):].split(".", 1)[0] if alarm.unit_id.startswith(prefix) else None
        if alarm.kind == "unsafe_action" and cid in self.specs and not alarm.refusal:
            self.refused[cid] = alarm.text
            alarms.resolve(self.ctx, alarm, "child changes refused")
            return True
        if alarm.kind == "blocked" and cid in self.specs and (cid in self.live or cid not in self.results):
            self.blocked.setdefault(cid, []).append(alarm)
            return True
        if alarm.kind == "budget_exhausted" and cid in self.live:
            moved, source = self._move_budget(cid, self.cfg["min_child_usd"])
            if moved:
                alarms.resolve(self.ctx, alarm, f"moved ${moved} to {self.uid(cid)} from {source}")
                return True
        return False

    def _handle(self, r):
        """Merge a done child. A failed one: the rule in _failure_rule. Returns a retry spec or None."""
        from kernel.unit import UnitStatus
        ctx = self.ctx
        uid = r.unit_id
        if why := self.refused.get(r.cid):
            r.status, r.detail = UnitStatus.guard_blocked, why
            r.changes.clear()
            r.partial.clear()
        self.results[r.cid] = r
        ctx.log.ours("child_report", f"{uid}: {r.status.value} · ${r.spent_usd:.4f}" +
                     (f" · {r.detail}" if r.detail else "")[:100], unit_id=uid, status=r.status.value,
                     detail=r.detail, over_usd=r.over_usd,
                     report=report_mod.compact(r.report))
        self.og.update(uid, status=r.status.value, budget={"spent_usd": round(
            self.og.units[uid]["budget"]["spent_usd"] + r.spent_usd, 6)})
        if r.status == UnitStatus.done and self._checked_merge(r):
            return None
        if ctx.cancel.is_set() or alarms.pending(ctx):
            return None
        action, why, dcs = self._failure_rule(r)
        ctx.log.ours("child_decision", f"{uid}: {action} · {why}"[:120], unit_id=uid, action=action, reason=why,
                     done_checks=dcs, attempt=self.specs[r.cid].attempt)
        if action == "retry":
            sp = self.specs[r.cid]
            note = (f"Your previous attempt ended {r.status.value}: {r.detail or ''}. Your files from it are in "
                    f"place. Finish only what failed: {', '.join(dcs)}.")
            if advice := s4.retry_note(ctx, uid):
                note += f"\n\n{advice}"
            return self._respec(sp, note, mode="execute", done_checks=dcs, seed=r.partial, cap=sp.share_usd)
        if action == "absorb":
            ok = self._parent_fix([f"done check {d}: sub-unit {uid} failed it twice" for d in dcs],
                                  list(self.specs[r.cid].owns), seed=r.partial, why=f"absorb {uid}")
            if ok:
                self.absorbed.add(r.cid)
                self.og.update(uid, status="absorbed")
        alarms.signal(ctx, "blocked", r.detail or why, unit_id=uid,
                      action="parent repaired the failed work" if r.cid in self.absorbed else "failed result refused")
        return None

    def _checked_merge(self, r, tries: int = 3) -> bool:
        """Merge a done report. When the unit's quality_bar is narrowed, only after a passing spot check.
        Audit S7: the spot check's pytest runs outside merge_lock. The lock is held to copy the parent's
        work, then to compare it with the copy that was checked and merge. If another merge or fix changed
        the work meanwhile, the check is stale and runs again (the last try holds the lock throughout)."""
        import contextlib
        from kernel.unit import UnitStatus
        from sandbox.manager import snapshot_files
        ctx, uid = self.ctx, r.unit_id
        for attempt in range(tries):
            last = attempt == tries - 1
            with self.merge_lock if last else contextlib.nullcontext():
                check, base = None, {}
                if requires_quality_recheck(ctx, uid):
                    check = self._spot_checks(only={r.cid}, before_merge=True, base=base)[r.cid]
                with self.merge_lock:
                    if check is not None and not last and snapshot_files(ctx.sandbox.work) != base:
                        continue
                    if check is not None and not check["passed"]:
                        r.status, r.detail = UnitStatus.failed, check["detail"]
                        r.partial, r.changes = r.changes, {}
                        r.checks = [check]
                        r.report = {**r.report, "status": r.status.value, "checks": r.checks}
                        self.og.update(uid, status=r.status.value)
                        return False
                    self._merge(r)
                    return True
        return False

    def _failure_rule(self, r) -> tuple[str, str, list[str]]:
        """retry | absorb | fail, by code: stops that aren't the child's work fail at once; the
        first failure is retried narrowed to its failing done checks; a second failure is absorbed
        by the parent when it is small (<= absorb_max_checks) and the money is there; else fail."""
        from kernel.unit import UnitStatus
        sp = self.specs[r.cid]
        if r.status in (UnitStatus.usage_limited, UnitStatus.auth_error, UnitStatus.cancelled,
                        UnitStatus.guard_blocked):
            return "fail", f"{r.status.value} isn't retried", []
        mine = [d.id for d in sp.charter.done_checks]
        dc = next((c for c in r.checks if c.get("name") == "done_checks"), None) or {}
        bad = [d for d in mine if d in (dc.get("missing") or []) + (dc.get("failing") or []) +
               (dc.get("skipped") or []) + (dc.get("hollow") or [])]
        failing = bad or mine  # not known which (it stopped before an audit, or another check failed): all
        left = self.ctx.ledger.left_usd()
        money = left is None or left * (1 - self.cfg["parent_reserve"]) >= self.cfg["min_child_usd"]
        if sp.attempt <= self.cfg["child_retries"] and money:
            return "retry", f"first failure; retry narrowed to {len(failing)} of {len(mine)} done check(s)", failing
        if len(failing) <= self.cfg["absorb_max_checks"] and money:
            return "absorb", f"failed again on {', '.join(failing)}: small enough for the parent", failing
        return "fail", ("no money for another attempt" if not money else
                        f"failed again on {len(failing)} done check(s): too much for the parent"), failing

    def _respec(self, sp, note: str, mode: str, done_checks: list[str] | None = None, seed: dict | None = None,
                cap: float | None = None):
        from kernel.child import ChildSpec
        ch = sp.charter.model_copy(deep=True)
        base = ch.goal.split("\n\nNOTE FROM THE PARENT UNIT:\n")[0]
        ch.goal = f"{base}\n\nNOTE FROM THE PARENT UNIT:\n{note}"
        if done_checks:
            ch.done_checks = [d for d in ch.done_checks if d.id in done_checks] or ch.done_checks
        led = self.ctx.ledger  # the free money less the parent's reserve, never more than its first share
        usd = round(led.left_usd() * (1 - self.cfg["parent_reserve"]), 4) if led.left_usd() is not None else None
        if usd is not None and cap is not None:
            usd = min(usd, cap)
        turns = int(led.left_turns() * (1 - self.cfg["parent_reserve"])) if led.left_turns() is not None else None
        ch.budget.usd, ch.budget.turns = usd, turns
        return ChildSpec(sp.cid, ch, sp.owns, usd, turns, title=sp.title, mode=mode, note=note,
                         attempt=sp.attempt + 1, sources=list(sp.sources), seed=dict(seed or {}),
                         share_usd=sp.share_usd)

    def _size_fixes(self, targets: dict[str, list[str]], round_: int) -> list:
        """A fix round's child specs, sized from what is left (delegate.split_fixes): one audit's
        reserve is held back, the rest is split over the fix children in money AND turns, none above
        its first share, none below the floor (min_child_usd; MIN_TASK_TURNS + one audit's turns). If not all reach it,
        the children with the most problems run and the rest are logged as fix_skipped."""
        from kernel.delegate import MIN_TASK_TURNS, AUDIT_RESERVE_TURNS, short_detail, split_fixes
        led = self.ctx.ledger
        order = list(self.specs)
        floor_turns = MIN_TASK_TURNS + AUDIT_RESERVE_TURNS  # a fix child: one work call and its own audit
        shares, skipped, self.fix_short = split_fixes(targets, led.left_usd(), led.left_turns(),
                                                      floor_usd=self.cfg["min_child_usd"], floor_turns=floor_turns,
                                                      order=order)
        for c in skipped:
            self.ctx.log.ours("fix_skipped", f"{self.uid(c)}: fix skipped · {short_detail(self.fix_short)}"[:120],
                              round=round_, unit_id=self.uid(c), problems=targets[c],
                              reason=short_detail(self.fix_short), **self.fix_short)
        fixes = []
        for c, (usd, turns) in shares.items():
            sp = self._respec(self.specs[c], "The parent's whole-result audit failed on your part:\n" +
                              "\n".join(f"- {x}" for x in targets[c]) + "\nFix it in your own paths and run "
                              "the tests.", mode="execute", cap=self.specs[c].share_usd)
            if usd is not None:
                sp.usd = min(usd, sp.share_usd) if sp.share_usd is not None else usd
            sp.turns = turns
            sp.charter.budget.usd, sp.charter.budget.turns = sp.usd, sp.turns
            fixes.append(sp)
        return fixes

    def _merge(self, r) -> None:
        """Copy a done child's owned changes into the parent's work, under the manifest."""
        from kernel.s2 import apply
        from sandbox.manager import snapshot_files
        ctx = self.ctx
        with self.merge_lock:
            self._verify(f"before merging {r.unit_id}")
            now = snapshot_files(ctx.sandbox.work)
            conflicts = [p for p in r.changes if now.get(p) != r.start.get(p)]
            if conflicts:  # disjoint slices make this a bug: loud, nothing copied
                ctx.log.ours("merge_conflict", f"BUG: {r.unit_id}'s files changed in the parent meanwhile: "
                                               f"{conflicts[0]}"[:120], files=conflicts, unit_id=r.unit_id)
                return
            apply(ctx.sandbox.work, r.changes)
            self.watch.merged(r.changes)
            self.merged.setdefault(r.cid, set()).update(r.changes)
            self.completed.add(r.cid)
        ctx.log.ours("merge_done", f"{r.unit_id}: {len(r.changes)} file(s) merged into the parent",
                     files=sorted(r.changes), unit_id=r.unit_id)

    def _verify(self, where: str) -> None:
        from kernel.unit import UnitStatus
        from kernel.unit_runner import UnitStop
        with self.merge_lock:
            if self.escaped:
                raise UnitStop(UnitStatus.guard_blocked, self.escaped)
            problems = self.watch.problems()
            if not problems:
                return
            who = sorted({self.uid(c) for c in self.live} | set(self.watch.suspects()))
            self.escaped = (f"files changed that only the parent may change ({where}): {problems[0]}; "
                            f"running then: {', '.join(who) or 'nothing'}")
            self.ctx.log.ours("guard_blocked", f"escape ({where}): {problems[0]}"[:120], kind="escape",
                              reason=self.escaped, problems=problems, running=who)
            alarms.signal(self.ctx, "unsafe_action", self.escaped, action="unit stopped")
            self.stop_all()
            raise UnitStop(UnitStatus.guard_blocked, self.escaped)

    # -- S3 commitments --------------------------------------------------------------------
    def _sample(self, cid: str, r=None) -> dict | None:
        import time
        from kernel.child import progress
        c = self.live.get(cid)
        if r is not None:
            done, total = r.progress
            spent, carved = r.spent_usd, (self.specs[cid].usd or 0)
        elif c is not None:
            done, total = progress(c)
            spent, carved = c.ledger.spent_usd, c.ledger.budget_usd or 0
        else:
            return None
        prog = round(done / total, 3) if total else 0.0
        spend = round(spent / carved, 3) if carved else 0.0
        if self.last_progress.get(cid, (None,))[0] != done:  # the stall clock only resets on progress
            self.last_progress[cid] = (done, time.monotonic())
        key = (done, total, round(spent, 4))
        if self.last_sample.get(cid) == key:
            return None
        self.last_sample[cid] = key
        data = {"unit_id": self.uid(cid), "done": done, "total": total, "progress": prog,
                "spent_usd": round(spent, 6), "carved_usd": carved, "spend": spend, "drift": round(spend - prog, 3),
                "t_s": round(self.ctx.ledger.elapsed_s(), 1)}
        self.ctx.log.ours("commitment_sample", f"{data['unit_id']}: {done}/{total} done · {int(spend * 100)}% of "
                                               f"${carved} spent", **data)
        return data

    def _commitments(self) -> None:
        """Drift (spending ahead of progress) or a stall (no progress for stall_s, whatever it
        spends) triggers one renegotiation per child."""
        import time
        from kernel.child import progress
        for cid in sorted(self.live.keys() & self.specs.keys()):
            data = self._sample(cid)
            if cid in self.renegotiated:
                continue
            if data is not None and data["spend"] >= self.cfg["renegotiate_spend"] \
                    and data["drift"] >= self.cfg["renegotiate_drift"]:
                self.renegotiated.add(cid)  # at most once per child per run
                self._renegotiate(cid, data, "drift")
                continue
            quiet = time.monotonic() - self.last_progress.get(cid, (None, time.monotonic()))[1]
            c = self.live.get(cid)
            if c is not None and quiet >= self.cfg["stall_s"]:
                done, total = progress(c)
                carved = c.ledger.budget_usd or 0
                stall = {"unit_id": self.uid(cid), "done": done, "total": total,
                         "progress": round(done / total, 3) if total else 0.0,
                         "spent_usd": round(c.ledger.spent_usd, 6), "carved_usd": carved,
                         "spend": round(c.ledger.spent_usd / carved, 3) if carved else 0.0, "drift": 0.0,
                         "stalled_s": round(quiet, 1)}
                self.renegotiated.add(cid)
                self._renegotiate(cid, stall, "stall")

    def _renegotiate(self, cid: str, data: dict, trigger: str) -> None:
        ctx = self.ctx
        c = self.live.get(cid)
        if c is None:
            return
        sp = self.specs[cid]
        mine = [d.id for d in sp.charter.done_checks]
        what = (f"has spent {int(data['spend'] * 100)}% of its ${data['carved_usd']} but finished "
                f"{data['done']}/{data['total']} of its tasks" if trigger == "drift" else
                f"has made no progress for {data.get('stalled_s')} s "
                f"({data['done']}/{data['total']} tasks, ${data['spent_usd']} of ${data['carved_usd']})")
        prompt = (f"Sub-unit {data['unit_id']} ({sp.title}) {what}. Its done checks: {', '.join(mine)}. The parent "
                  f"has ${ctx.ledger.left_usd()} unreserved. Choose: extend (give it more money: say how much), "
                  "trim (name done checks it no longer has to deliver; the parent takes them over), or none.")
        _call, res = ctx.call("renegotiate", "parent", prompt, schema=RENEGOTIATION_SCHEMA, workdir=ctx.sandbox.work)
        d = res.structured if isinstance(res.structured, dict) else {}
        action, want = d.get("action") or "none", float(d.get("usd") or 0.0)
        moved, source, dropped = 0.0, None, []
        if action == "extend" and want > 0:
            want = min(want, self.cfg["max_extend_frac"] * (sp.usd or 0))
            moved, source = self._move_budget(cid, want)
            if moved <= 0:
                action = "none"
        elif action == "trim":
            dropped = self._trim(cid, [x for x in (d.get("drop_done_checks") or []) if x in mine])
            if not dropped:
                action, dropped = "none", []
        elif action == "extend":
            action = "none"
        ctx.log.ours("renegotiation", f"{data['unit_id']}: {action}" + (f" +${moved} from {source}" if moved else "")
                     + (f" · dropped {', '.join(dropped)}" if dropped else "") + f" · {d.get('reason') or ''}"[:100],
                     unit_id=data["unit_id"], action="move" if moved and source != "parent" else action,
                     usd=moved or None, reason=d.get("reason"), source=source, trigger=trigger, sample=data,
                     dropped=dropped)

    def _trim(self, cid: str, checks: list[str]) -> list[str]:
        """Transfer a subset of the assigned checks to the parent while retaining the whole bar."""
        from kernel import protocol, restructure

        with self.merge_lock:
            uid = self.uid(cid)
            if cid not in self.live or not checks or not allocation_allowed(self.ctx, "quality_bar", uid):
                return []
            sp = self.specs[cid]
            mine = {d.id for d in sp.charter.done_checks}
            parent_checks = {d.id for d in self.charter.done_checks}
            dropped = set(checks)
            if not dropped < mine or not dropped <= parent_checks:
                return []
            charter = {"goal": sp.charter.goal, "done_checks": [d.model_dump() for d in sp.charter.done_checks
                                                                if d.id not in dropped]}
            plan = restructure.recharter(self.og.to_json(), uid, charter,
                                         f"Parent takes over done checks {', '.join(sorted(dropped))}.")
        return sorted(dropped) if protocol.submit(self.ctx, plan) else []

    def apply_s4(self, cid: str, proposal: s5.Proposal) -> tuple[bool, str]:
        from kernel import protocol, restructure

        with self.merge_lock:
            if cid not in self.specs or cid not in self.live or cid in self.refused:
                return False, "The proposed change needs an active child assignment."
        details = proposal.details
        if proposal.action == "rescope":
            dropped = self._trim(cid, details.drop_done_checks)
            if dropped:
                return True, f"The parent took over done checks {', '.join(dropped)}."
            return False, "The parent cannot take over the proposed checks."
        if proposal.action == "budget":
            moved, source = self._move_budget(cid, details.budget_usd or 0)
            if moved:
                return True, f"Transferred ${moved} to {self.uid(cid)} from {source}."
            return False, "The requested transfer is unauthorized or exceeds available money."
        plan = restructure.split(self.og.to_json(), self.uid(cid), reason=details.note.strip() or proposal.why)
        if protocol.submit(self.ctx, plan):
            return True, "The protocol split the child's assignment."
        return False, "The restructuring protocol refused the split."

    def _move_budget(self, cid: str, usd: float) -> tuple[float, str | None]:
        """From the parent's free money, else from the sibling with the most unspent. The parent's
        reservations and the children's ledgers move together, under the parent ledger's lock."""
        led = self.ctx.ledger
        usd = round(usd, 6)
        if usd <= 0 or self.ctx.cancel.is_set() or not allocation_allowed(self.ctx, "budget_allocation", self.uid(cid)):
            return 0.0, None
        with self.merge_lock, led._lock:
            child = self.live.get(cid)
            if child is None or child.ledger.budget_usd is None:
                return 0.0, None
            sp = self.specs[cid]
            key = f"carve:{cid}#{sp.attempt}"
            if (led.reserved.get(key) or {}).get("usd") is None:
                return 0.0, None
            source = None
            if led.grow(key, usd):
                source = "parent"
            else:
                donors = sorted(((s, c) for s, c in self.live.copy().items() if s != cid),
                                key=lambda sc: -(sc[1].ledger.left_usd() or 0))
                for sid, sc in donors:
                    donor = self.specs[sid]
                    donor_key = f"carve:{sid}#{donor.attempt}"
                    with sc.ledger._lock:
                        spare = (sc.ledger.left_usd() or 0) - self.cfg["min_child_usd"]
                        # A transfer cannot cover an existing deficit in the parent's ledger.
                        if spare >= usd and (led.left_usd() or 0) >= 0 and led.grow(donor_key, -usd):
                            sc.ledger.grow_budget(-usd)
                            led.grow(key, usd)
                            donor.usd = donor.charter.budget.usd = sc.ledger.budget_usd
                            source = self.uid(sid)
                            break
            if source is not None:
                child.ledger.grow_budget(usd)
                sp.usd = sp.charter.budget.usd = child.ledger.budget_usd
                self.ctx.log.ours("budget_moved", f"{self.uid(cid)} received ${usd}", unit_id=self.uid(cid),
                                  usd=usd, source=source, carved_usd=sp.usd, structural=False)
                return usd, source
        return 0.0, None

    # -- step 7: integration ---------------------------------------------------------------
    def _spot_checks(self, only: set[str] | None = None, *, before_merge: bool = False,
                     base: dict | None = None) -> dict[str, dict]:
        """S3*: re-run each done child's done checks from scratch on the merged result, with the
        Stage 2 done-check runner (hollow tests caught), and compare with what the child reported.
        Only the copy of the parent's work holds merge_lock. `base` receives the files that were copied."""
        from kernel import audit
        from kernel.s2 import apply
        from sandbox.manager import safe_pytest, snapshot_files
        ctx = self.ctx
        todo = [cid for cid in sorted(self.results.keys() & self.specs.keys()) if self.results[cid].status.value == "done"
                and (only is None or cid in only)]
        if not todo:
            return {}
        with self.merge_lock:
            self.n += 1
            n = self.n
            copy = ctx.sandbox.copy_work(f"spot-{n}")
        if base is not None:
            base.update(snapshot_files(copy))
        if before_merge:
            for cid in todo:
                apply(copy, self.results[cid].changes)
        tests = safe_pytest(copy, ["."], ctx.sandbox.base / f"spot-{n}-scratch", name="spot")  # once, for all
        checked = {}
        for cid in todo:
            r = self.results[cid]
            sp = self.specs[cid]
            changed = sorted(self.merged.get(cid) or [])
            if before_merge:
                changed = sorted({*changed, *r.changes, *audit.owned_files(copy, sp.owns)})
            dc = audit.done_check_status(tests, copy, ctx.sandbox.base / f"spot-{n}-{cid}", sp.charter, changed)
            claimed = next((c for c in (r.report.get("checks") or []) if c.get("name") == "done_checks"), None)
            claimed_ok = bool(claimed and claimed.get("passed"))
            ok = dc["passed"] and claimed_ok
            uid = self.uid(cid)
            ids = [d.id for d in sp.charter.done_checks]
            detail = f"its done checks {', '.join(ids)} pass on the merged result" if dc["passed"] else dc["detail"]
            if dc["passed"] and not claimed_ok:
                detail = "the merged result passes, but its own report doesn't show its done checks passing"
            checked[cid] = {**dc, "passed": ok, "detail": detail}
            ctx.log.ours("spot_check", f"{uid}: {'pass' if ok else 'MISMATCH'} · {detail}"[:120], unit_id=uid,
                         passed=ok, claimed="done", detail=detail, done_checks=ids, missing=dc["missing"],
                         failing=dc["failing"], hollow=dc["hollow"], skipped=dc["skipped"],
                         recheck=cid in self.recheck, attempt=sp.attempt)
            if not ok:
                ctx.log.ours("report_mismatch", f"{uid} reported done; spot check: {detail}"[:120], kind="spot_check",
                             claimed="done", actual=detail, unit_id=uid)
                self.og.update(uid, trust="low")
        return checked

    def fix_targets(self, checks: list[dict], findings: list[dict]) -> dict[str, list[str]]:
        """Who fixes each failure: the child owning the file it names, else the child owning the
        done check; a done check the parent took over, or a file no child owns, goes to the parent
        (an execute worker with Edit rules for exactly those paths: self.parent_paths)."""
        import re
        from kernel.child import REGISTRY_FILE
        from kernel.plan import covers
        specs = self.specs
        dc_owner = {d.id: cid for cid, sp in specs.items() for d in sp.charter.done_checks}
        out: dict[str, list[str]] = {}
        self.parent_paths = set()

        def owners_in(text: str) -> list[str]:
            hits, text = [], text.replace("\\", "/")  # Windows tracebacks
            for cid, sp in specs.items():
                for o in sp.owns:
                    n = o.rstrip("/")
                    mod = n[:-3].replace("/", ".") if n.endswith(".py") else n.replace("/", ".") if o.endswith("/") else None
                    if n and (n in text or (mod and mod in text)):
                        hits.append(cid)
                        break
            return hits

        def unowned_in(text: str) -> list[str]:
            found = {m.lstrip("./") for m in re.findall(r"[\w./-]+\.[A-Za-z]{1,5}\b", text)}
            return sorted(p for p in found if p and p != REGISTRY_FILE
                          and ("/" in p or (self.ctx.sandbox.work / p).exists())
                          and not any(covers(o, p) for sp in specs.values() for o in sp.owns))

        dc_idea = {d.id: d.test_idea for d in self.charter.done_checks}

        def route(text: str, dcid: str | None, line: str) -> None:
            if dcid in self.held:  # cross-cutting: kept by the parent from the start
                out.setdefault(PARENT, []).append(f"{line} ({dc_idea.get(dcid, '')})")
                self.parent_paths |= self.held_paths
                return
            if dcid in self.trimmed:
                out.setdefault(PARENT, []).append(line)
                self.parent_paths |= set(specs[self.trimmed[dcid]].owns)
                return
            owners = owners_in(text)
            if owners:
                for cid in owners:
                    out.setdefault(cid, []).append(line)
                return
            if dcid in dc_owner:
                out.setdefault(dc_owner[dcid], []).append(line)
                return
            paths = unowned_in(text)
            # Only the parent's own tests named (found live: 830da318 sent a held test's failure in
            # c2's code to the parent twice, which can't edit it): the child whose code they import fixes it.
            work = self.ctx.sandbox.work
            tests = [p for p in paths if drv_mod.area(p) is None and (work / p).is_file()]
            if paths and len(tests) == len(paths):
                owners = owners_in("\n".join((work / p).read_text(encoding="utf-8", errors="replace") for p in tests))
                for cid in owners:
                    out.setdefault(cid, []).append(f"{line} (the failing test is {', '.join(tests)}; it exercises your code)")
                if owners:
                    return
            if paths:
                out.setdefault(PARENT, []).append(line)
                self.parent_paths |= set(paths)
                return
            biggest = max(specs, key=lambda c: len(specs[c].charter.done_checks))  # nothing else to go on
            out.setdefault(biggest, []).append(line)
        for c in checks:
            if c["passed"]:
                continue
            if c["name"] == "done_checks":
                for kind in ("missing", "failing", "skipped", "hollow"):
                    for dcid in c.get(kind) or []:
                        route("", dcid, f"done check {dcid}: {kind}")
                continue
            route(f"{c.get('detail', '')}\n{c.get('output_tail', '')}", None, f"{c['name']}: {c['detail']}")
        for f in findings:
            if f.get("severity") == "high":
                route(f"{f.get('what', '')} {f.get('evidence', '')}", f.get("done_check") or None,
                      f"review: {f.get('what', '')} ({f.get('evidence', '')})")
        return out

    def _parent_fix(self, problems: list[str], paths: list[str], seed: dict | None = None, why: str = "") -> bool:
        """The parent's own execute worker, for work no child owns (or a failed child's, absorbed):
        it works in a copy with Edit rules for exactly `paths`; the kernel copies back only those."""
        from kernel import config, s2
        from kernel.guard import ownership_violations
        from kernel.plan import covers
        from kernel.unit_runner import WORKER_SCHEMA
        from sandbox.manager import snapshot_files
        ctx = self.ctx
        if not paths:
            return False

        def mine(p: str) -> bool:
            return any(covers(o, p) for o in paths)
        with self.merge_lock:
            self._verify(f"before the parent's fix ({why})")
            self.n += 1
            ws = ctx.sandbox.copy_work(f"parent-fix-{self.n}")
            before = snapshot_files(ctx.sandbox.work)
        if seed:
            s2.apply(ws, {p: b for p, b in seed.items() if mine(p)})
        start = snapshot_files(ws)
        base = [t for t in (config.role_config("worker").tools or []) if t not in ("Edit", "Write")]
        prompt = ("You are the parent unit, fixing work no sub-unit owns. Problems:\n" +
                  "\n".join(f"- {p}" for p in problems) + f"\n\nYou may change only: {', '.join(sorted(paths))}.\n\n"
                  f"The whole goal, for context:\n{self.charter.goal}\n\nFix them and run the tests.")
        _call, res = ctx.call("work", "worker", prompt, schema=WORKER_SCHEMA, workdir=ws,
                              tools=base + s2.edit_rules(sorted(paths)))
        after = snapshot_files(ws)
        viol = ownership_violations(start, after, sorted(paths))
        changes = {p: after.get(p) for p in set(after) | set(before) if mine(p) and after.get(p) != before.get(p)}
        if viol:
            ctx.log.ours("guard_blocked", f"slice (parent fix): {viol[0]}"[:120], kind="slice",
                         reason="the parent's fix worker changed files outside its paths", problems=viol)
            alarms.signal(ctx, "unsafe_action", viol[0], action="changes discarded")
            changes = {}
        with self.merge_lock:
            self._verify(f"after the parent's fix ({why})")
            s2.apply(ctx.sandbox.work, changes)
            self.watch.merged(changes)
        ctx.log.ours("parent_fix", f"parent fix ({why}): {len(changes)} file(s) in {', '.join(sorted(paths))}"[:120],
                     problems=problems, paths=sorted(paths), files=sorted(changes), reason=why,
                     status=res.structured.get("status") if isinstance(res.structured, dict) else None)
        return bool(changes)

    def run(self) -> tuple[bool, list[dict], list[dict], int]:
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from kernel.child import REGISTRY_FILE
        from kernel.delegate import budget_stop, short_detail
        from kernel.guard import EscapeWatch
        from kernel.unit import UnitStatus
        from kernel.unit_runner import NeedsHuman, UnitStop
        ctx = self.ctx
        if saved := ctx.checkpoint.get("unfold"):
            specs = self._restore(saved)
            alarms.resume_restructures(ctx)
        else:
            specs, why = self._contracts()
            if not specs:
                raise UnitStop(UnitStatus.failed, f"unfold: no valid interface registry ({why})")
        if ctx.box_watch is not None:  # a child that unfolds: check its box, then this watch takes over
            ctx.check_box("before unfolding")
            ctx.box_watch = None
        kernel_files = {REGISTRY_FILE: self.registry.matches_file}
        if ctx.parent_unit_id is None:
            from kernel.functions import table_of
            kernel_files["functions.json"] = table_of(ctx).matches_file
            kernel_files[s4.REQUIREMENTS_FILE] = lambda f: not f.is_symlink()
        if self.og.path is not None and self.og.path.parent == ctx.run_dir:
            kernel_files["orggraph.json"] = self.og.matches_file
        from kernel.child import charter_file_check
        kernel_files["charter.json"] = charter_file_check(ctx)
        self.watch = EscapeWatch(ctx.sandbox.work, ctx.run_dir, ctx.log.path.parent, ctx.run_id, kernel_files,
                                 skip=("children/",))
        ctx.escalate = self.propose
        if ctx.slots is None:  # one worker cap for the whole run, made by the first unfolding unit
            ctx.slots = threading.Semaphore(int(self.cfg["max_workers_total"]))
        lim = ctx.task.limits
        passed, checks, findings, rounds = False, [], [], 0
        if self.audit_round:
            self.cfg["child_retries"] = self.cfg["absorb_max_checks"] = 0
        with ThreadPoolExecutor(max_workers=max(1, len(specs))) as pool:
            try:
                self._carve_shares(specs)
                failed = self._run_children(specs, pool)
                alarms.check_pause(ctx)
                if failed and not self.audit_round:
                    raise UnitStop(UnitStatus.failed, f"child unit(s) {', '.join(failed)} failed: "
                                                      f"{self.results[failed[0]].detail or ''}"[:300])
                self._spot_checks()
                for round_ in range(self.audit_round, lim.integration_rounds + 1):
                    rounds = round_
                    self._verify(f"before audit {round_}")
                    passed, checks, findings = self.audit_fn(ctx, self.charter, round_)
                    self._verify(f"after audit {round_}")
                    advice = s4.audit_feedback(ctx, self.charter, passed, checks, findings)
                    diagnosis.poll(ctx)
                    if passed or round_ == lim.integration_rounds:
                        if advice and ctx.parent_unit_id:
                            s4.retry_note(ctx, ctx.unit_id, advice)
                        break
                    targets = self.fix_targets(checks, findings)
                    if advice:
                        for problems in targets.values():
                            problems.append(advice)
                    ctx.log.ours("integration_round", f"round {round_ + 1}: fixes for "
                                                      f"{', '.join(targets)}"[:120], round=round_ + 1,
                                 fix_units=[{"unit_id": ctx.unit_id if c == PARENT else self.uid(c), "problems": p,
                                             **({"paths": sorted(self.parent_paths)} if c == PARENT else {})}
                                            for c, p in targets.items()])
                    parent_fixed = False
                    if PARENT in targets:
                        parent_fixed = self._parent_fix(targets.pop(PARENT), sorted(self.parent_paths),
                                                        why=f"round {round_ + 1}")
                    self.cfg["child_retries"] = 0  # a fix run that fails isn't retried or absorbed:
                    self.cfg["absorb_max_checks"] = 0  # the next audit decides
                    fixes = self._size_fixes(targets, round_ + 1)
                    if targets and not fixes and not parent_fixed:
                        alarms.signal(ctx, "budget_exhausted", "no fix child can start", action="fix round skipped")
                        alarms.poll(ctx)
                        raise budget_stop(ctx.ledger, short_detail(self.fix_short, "a fix child's share"))
                    if fixes:
                        self.audit_round = round_ + 1
                        self._run_children(fixes, pool)
                        self._spot_checks(only={sp.cid for sp in fixes})  # fix runs are spot-checked too
            except NeedsHuman:
                self.og.update(ctx.unit_id, status="needs_human")
                raise
            except BaseException as e:
                self.stop_all()  # stopping the parent stops its children, processes included
                st = getattr(e, "status", None)
                self.og.update(ctx.unit_id, status=st.value if st is not None else "failed")
                raise
        self.og.update(ctx.unit_id, status="done" if passed else "failed", mode="unfold")
        return passed, checks, findings, rounds

    def summary(self) -> dict:
        """The report's `structure` section."""
        from kernel import loadmeter
        from log.events import read_events
        events = read_events(self.ctx.log.path)
        best = self.decision.best or {}
        return {"chosen": best.get("name"), "reason": self.decision.reason,
                "children": [dict(u, budget=dict(u["budget"])) for uid, u in self.og.units.items()
                             if u["parent"] == self.ctx.unit_id],
                "registry": {"version": self.registry.version if self.registry else 0,
                             "interfaces": self.registry.as_list() if self.registry else []},
                "renegotiated": sorted(self.renegotiated), "absorbed": sorted(self.absorbed),
                "trimmed": dict(self.trimmed), "held": sorted(self.held),
                "load": loadmeter.org_load(events, self.ctx.unit_id, self.decision.inputs)}
