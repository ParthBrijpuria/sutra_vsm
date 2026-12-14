"""Stage 3: one level of unfolding, at the root unit.

decide_structure (step 4)   activity model -> drivers -> the evaluator (kernel/mode.py) -> unfold_decision
Unfolding (steps 5-7)       child charters, the interface registry, children in parallel, commitments,
                            integration, spot checks, the report's structure section
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from kernel import activities as act_mod, drivers as drv_mod, mode as mode_mod

if TYPE_CHECKING:
    from kernel.charter import Charter
    from kernel.unit_runner import Ctx


def decide_structure(ctx: "Ctx", charter: "Charter", choice: mode_mod.Choice) -> mode_mod.Decision:
    """Execute, delegate or unfold, logged as unfold_decision with every candidate and number.
    Small jobs (the Stage 2 rule says execute) and forced execute/delegate skip the model calls."""
    requested = choice.requested
    if requested in ("execute", "delegate") or (requested == "auto" and not choice.candidate):
        kind = requested if requested != "auto" else "execute"
        why = f"asked for {requested}" if requested != "auto" else f"{choice.reason}: no activity model needed"
        d = mode_mod.Decision(kind, why, [{"kind": kind, "name": kind, "children": [], "terms": {}, "net": 0.0,
                                           "rules": [{"rule": "Stage 2 rule" if requested == "auto" else "forced",
                                                      "passed": True, "detail": choice.reason}],
                                           "passed": True, "chosen": True}],
                              {**choice.inputs, "activity_model": False}, requested)
        _log(ctx, d)
        return d
    ag, why = act_mod.model(ctx, charter)
    if ag is None:
        kind = "delegate"  # a candidate without a usable activity model: Stage 2 decides (planner)
        d = mode_mod.Decision(kind, f"no valid activity model ({why}): the Stage 2 planner decides", [],
                              {**choice.inputs, "activity_model": False}, requested)
        _log(ctx, d)
        return d
    rows, coupling = drv_mod.assess(ctx, ag)
    d = mode_mod.evaluate(ag, rows, coupling, charter.model_dump(), ctx.ledger.left_usd(), mode_mod.unfold_config(),
                          requested, ctx.task.limits.max_parallel)
    d.inputs = {**choice.inputs, **d.inputs, "activity_model": True}
    d.ag, d.rows, d.coupling = ag, rows, coupling
    _log(ctx, d)
    return d


def _log(ctx: "Ctx", d: mode_mod.Decision) -> None:
    ctx.log.ours("unfold_decision", f"{d.chosen}: {d.reason}"[:120], **d.as_event())


RENEGOTIATION_SCHEMA = {
    "title": "renegotiation",
    "type": "object",
    "properties": {"action": {"type": "string", "enum": ["extend", "trim", "none"]},
                   "usd": {"type": "number", "description": "extend: how much more money it needs"},
                   "reason": {"type": "string"}},
    "required": ["action", "reason"],
}
# The tracker's knobs (engines.yaml unfold: may override them).
COMMIT_DEFAULTS = {"poll_s": 2.0, "renegotiate_spend": 0.6, "renegotiate_drift": 0.4, "max_extend_frac": 0.5,
                   "max_workers_total": 4, "child_retries": 1}


class Unfolding:
    """One unfold run at the root: contracts first, children in parallel, the parent integrates.
    Decisions (merge, retry, renegotiate, fix routing) all happen in the thread calling run();
    child threads only run children."""

    def __init__(self, ctx: "Ctx", charter: "Charter", decision: mode_mod.Decision, audit_fn):
        import threading
        from kernel.orggraph import OrgGraph
        self.ctx, self.charter, self.decision, self.audit_fn = ctx, charter, decision, audit_fn
        self.cfg = {**COMMIT_DEFAULTS, **mode_mod.unfold_config()}
        self.merge_lock = threading.RLock()
        self.live: dict = {}  # cid -> the child's Ctx while it runs
        self.specs: dict = {}  # cid -> its latest ChildSpec
        self.results: dict = {}  # cid -> its latest ChildResult
        self.renegotiated: set[str] = set()
        self.recheck: set[str] = set()  # children whose interface changed under them: spot-checked at the end
        self.last_sample: dict = {}
        self.registry = None
        self.escaped: str | None = None
        self.og = OrgGraph(ctx.unit_id, ctx.run_dir / "orggraph.json",
                           on_change=lambda v, data: ctx.log.ours("orggraph_version", f"org graph v{v}", version=v,
                                                                  orggraph=data))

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
            uid = f"{ctx.unit_id}.{sp.cid}"
            self.og.add(uid, parent=ctx.unit_id, depth=ctx.depth + 1, title=sp.title, owns=sp.owns,
                        done_checks=[d.id for d in sp.charter.done_checks], activities=c["activities"])
        for i in self.registry.items.values():
            for u in i["users"]:
                self.og.link(f"{ctx.unit_id}.{i['owner']}", f"{ctx.unit_id}.{u}", f"interface:{i['name']}")
        return specs, None

    # -- S2 upward: a child's proposal to change a shared interface --------------------------
    def propose(self, from_unit: str, task_id: str | None, proposal: dict) -> tuple[bool, str, dict | None]:
        """Code checks, then one parent call. Accepted: version bump, siblings notified."""
        from kernel import s2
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
            others = [f"{ctx.unit_id}.{u}" for u in [item["owner"], *item["users"]] if u != cid]
            self.recheck |= {u.rsplit(".", 1)[-1] for u in others}
            ctx.log.ours("interface_notified", f"{name} v{reg.version}: notified {', '.join(others) or 'nobody'}",
                         interface=name, version=reg.version, units=others)
        ctx.log.ours("interface_decided", f"parent: {name} {'ACCEPTED' if accept else 'REJECTED'} · "
                                          f"{d.get('reason') or ''}"[:120], interface=name, accept=accept,
                     decision="accepted" if accept else "rejected", reason=d.get("reason"), from_unit=from_unit,
                     requeued=[task_id] if task_id else [], interfaces_version=reg.version)
        return accept, d.get("reason") or "", reg.items[name] if accept else None

    # -- step 6: children in parallel ---------------------------------------------------------
    def _carve_shares(self, specs: list) -> None:
        led = self.ctx.ledger
        k = max(1, len(specs))
        usd, turns = led.left_usd(), led.left_turns()
        for sp in specs:
            sp.usd = round(usd * (1 - self.cfg["parent_reserve"]) / k, 4) if usd is not None else None
            sp.turns = int(turns * (1 - self.cfg["parent_reserve"]) / k) if turns is not None else None
            sp.charter.budget.usd, sp.charter.budget.turns = sp.usd, sp.turns

    def _run_children(self, specs: list, pool) -> list:
        """Run these children; merge each as it finishes; retry a failed one once; renegotiate drift.
        Returns the cids that failed for good."""
        from concurrent.futures import FIRST_COMPLETED, wait
        from kernel.child import run_child
        ctx = self.ctx
        futures = {}
        for sp in specs:
            self.specs[sp.cid] = sp
            self.og.update(f"{ctx.unit_id}.{sp.cid}", status="running", attempts=sp.attempt, mode=sp.mode,
                           budget={"carved_usd": sp.usd})
            futures[pool.submit(run_child, ctx, sp, self.registry.data(), self.live)] = sp.cid
        failed = []
        while futures:
            done, _ = wait(futures, timeout=self.cfg["poll_s"], return_when=FIRST_COMPLETED)
            if not done:
                self._commitments()
                continue
            for f in sorted(done, key=lambda f: futures[f]):
                cid = futures.pop(f)
                r = f.result()
                self.live.pop(cid, None)
                self._sample(cid, r)
                retry = self._handle(r)
                if retry is not None:
                    self.specs[cid] = retry
                    self.og.update(f"{ctx.unit_id}.{cid}", status="running", attempts=retry.attempt, mode=retry.mode)
                    futures[pool.submit(run_child, ctx, retry, self.registry.data(), self.live)] = cid
                elif r.status.value != "done":
                    failed.append(cid)
            self._commitments()
        return failed

    def _handle(self, r):
        """Merge a done child; a failed one gets one retry (narrowed: one worker, the failure as a
        note, a fresh carve), else it fails for good. Returns the retry spec or None."""
        from kernel.unit import UnitStatus
        ctx = self.ctx
        uid = r.unit_id
        self.results[r.cid] = r
        ctx.log.ours("child_report", f"{uid}: {r.status.value} · ${r.spent_usd:.4f}" +
                     (f" · {r.detail}" if r.detail else "")[:100], unit_id=uid, status=r.status.value,
                     detail=r.detail, report={k: r.report.get(k) for k in ("status", "summary", "checks", "open_issues",
                                                                            "changed_files", "spend", "work_mode")})
        self.og.update(uid, status=r.status.value, budget={"spent_usd": round(
            self.og.units[uid]["budget"]["spent_usd"] + r.spent_usd, 6)})
        if r.status == UnitStatus.done:
            self._merge(r)
            return None
        sp = self.specs[r.cid]
        stop_now = r.status in (UnitStatus.usage_limited, UnitStatus.auth_error, UnitStatus.cancelled,
                                UnitStatus.guard_blocked) or ctx.cancel.is_set()
        if stop_now or sp.attempt > self.cfg["child_retries"]:
            return None
        retry = self._respec(sp, f"Your previous attempt ended {r.status.value}: {r.detail or ''}. "
                                 "Do the same part again, carefully, as one worker.", mode="execute")
        left = ctx.ledger.left_usd()
        if left is not None and (retry.usd or 0) < self.cfg["min_child_usd"]:
            return None
        return retry

    def _respec(self, sp, note: str, mode: str):
        from kernel.child import ChildSpec
        ch = sp.charter.model_copy(deep=True)
        base = ch.goal.split("\n\nNOTE FROM THE PARENT UNIT:\n")[0]
        ch.goal = f"{base}\n\nNOTE FROM THE PARENT UNIT:\n{note}"
        led = self.ctx.ledger  # a retry or fix run gets the free money less the parent's reserve
        usd = round(led.left_usd() * (1 - self.cfg["parent_reserve"]), 4) if led.left_usd() is not None else None
        turns = int(led.left_turns() * (1 - self.cfg["parent_reserve"])) if led.left_turns() is not None else None
        ch.budget.usd, ch.budget.turns = usd, turns
        return ChildSpec(sp.cid, ch, sp.owns, usd, turns, title=sp.title, mode=mode, note=note,
                         attempt=sp.attempt + 1)

    def _merge(self, r) -> None:
        """Copy a done child's owned changes into the parent's work, under the manifest."""
        ctx = self.ctx
        with self.merge_lock:
            self._verify(f"before merging {r.unit_id}")
            from sandbox.manager import snapshot_files
            now = snapshot_files(ctx.sandbox.work)
            conflicts = [p for p in r.changes if now.get(p) != r.start.get(p)]
            if conflicts:  # disjoint slices make this a bug: loud, nothing copied
                ctx.log.ours("merge_conflict", f"BUG: {r.unit_id}'s files changed in the parent meanwhile: "
                                               f"{conflicts[0]}"[:120], files=conflicts, unit_id=r.unit_id)
                return
            from kernel.s2 import apply
            apply(ctx.sandbox.work, r.changes)
            self.watch.merged(r.changes)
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
            who = sorted({f"{self.ctx.unit_id}.{c}" for c in self.live} | set(self.watch.suspects()))
            self.escaped = (f"files changed that only the parent may change ({where}): {problems[0]}; "
                            f"running then: {', '.join(who) or 'nothing'}")
            self.ctx.log.ours("guard_blocked", f"escape ({where}): {problems[0]}"[:120], kind="escape",
                              reason=self.escaped, problems=problems, running=who)
            self.ctx.cancel.set()
            raise UnitStop(UnitStatus.guard_blocked, self.escaped)

    # -- S3 commitments --------------------------------------------------------------------
    def _sample(self, cid: str, r=None) -> dict | None:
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
        key = (done, total, round(spent, 4))
        if self.last_sample.get(cid) == key:
            return None
        self.last_sample[cid] = key
        data = {"unit_id": f"{self.ctx.unit_id}.{cid}", "done": done, "total": total, "progress": prog,
                "spent_usd": round(spent, 6), "carved_usd": carved, "spend": spend, "drift": round(spend - prog, 3),
                "t_s": round(self.ctx.ledger.elapsed_s(), 1)}
        self.ctx.log.ours("commitment_sample", f"{data['unit_id']}: {done}/{total} done · {int(spend * 100)}% of "
                                               f"${carved} spent", **data)
        return data

    def _commitments(self) -> None:
        for cid in sorted(self.live):
            data = self._sample(cid)
            if data is None or cid in self.renegotiated:
                continue
            if data["spend"] >= self.cfg["renegotiate_spend"] and data["drift"] >= self.cfg["renegotiate_drift"]:
                self.renegotiated.add(cid)  # at most once per child per run
                self._renegotiate(cid, data)

    def _renegotiate(self, cid: str, data: dict) -> None:
        ctx = self.ctx
        c = self.live.get(cid)
        if c is None:
            return
        prompt = (f"Sub-unit {data['unit_id']} ({self.specs[cid].title}) has spent {int(data['spend'] * 100)}% of its "
                  f"${data['carved_usd']} but finished {data['done']}/{data['total']} of its tasks. The parent has "
                  f"${ctx.ledger.left_usd()} unreserved. Choose: extend (give it more money: say how much), trim "
                  "(it must make do: its scope stays, no new money), or none.")
        _call, res = ctx.call("renegotiate", "parent", prompt, schema=RENEGOTIATION_SCHEMA, workdir=ctx.sandbox.work)
        d = res.structured if isinstance(res.structured, dict) else {}
        action, want = d.get("action") or "none", float(d.get("usd") or 0.0)
        moved, source = 0.0, None
        if action == "extend" and want > 0:
            want = min(want, self.cfg["max_extend_frac"] * (self.specs[cid].usd or 0))
            moved, source = self._move_budget(cid, want)
            if moved <= 0:
                action = "none"
        ctx.log.ours("renegotiation", f"{data['unit_id']}: {action}" + (f" +${moved} from {source}" if moved else "") +
                     f" · {d.get('reason') or ''}"[:100], unit_id=data["unit_id"],
                     action="move" if moved and source != "parent" else action, usd=moved or None,
                     reason=d.get("reason"), source=source, trigger=data)

    def _move_budget(self, cid: str, usd: float) -> tuple[float, str | None]:
        """From the parent's free money, else from the sibling with the most unspent. The parent's
        reservations and the children's ledgers move together, under the parent ledger's lock."""
        led = self.ctx.ledger
        child = self.live.get(cid)
        if child is None:
            return 0.0, None
        key = f"carve:{cid}#{self.specs[cid].attempt}"
        with led._lock:
            if (led.left_usd() or 0) >= usd and led.grow(key, usd):
                child.ledger.grow_budget(usd)
                return round(usd, 6), "parent"
            donors = sorted(((s, c) for s, c in self.live.items() if s != cid),
                            key=lambda sc: -(sc[1].ledger.left_usd() or 0))
            for sid, sc in donors:
                spare = (sc.ledger.left_usd() or 0) - self.cfg["min_child_usd"]
                if spare >= usd and sc.ledger.grow_budget(-usd):
                    led.grow(f"carve:{sid}#{self.specs[sid].attempt}", -usd)
                    led.grow(key, usd)
                    child.ledger.grow_budget(usd)
                    return round(usd, 6), f"{self.ctx.unit_id}.{sid}"
        return 0.0, None

    # -- step 7: integration ---------------------------------------------------------------
    def _spot_checks(self) -> None:
        """S3*: re-run a sample of each child's checks from scratch on the merged result."""
        from kernel.audit import is_test_file
        from sandbox.manager import safe_pytest
        ctx = self.ctx
        with self.merge_lock:
            copy = ctx.sandbox.copy_work("spot")
        for cid in sorted(self.results):
            r = self.results[cid]
            if r.status.value != "done":
                continue
            tests = sorted(p for p in r.changes if is_test_file(p) and p.endswith(".py") and r.changes[p] is not None)
            if not tests:
                res = {"passed": 0, "total": 0, "failed": 0, "errors": 0, "exit_code": None}
            else:
                res = safe_pytest(copy, tests, ctx.sandbox.base / f"spot-{cid}", name=f"spot_{cid}")
            ok = bool(tests) and res["exit_code"] is not None and res["passed"] > 0 and not res["failed"] \
                and not res["errors"]
            uid = f"{ctx.unit_id}.{cid}"
            detail = (f"{res['passed']}/{res['total']} of its tests pass from scratch" if tests
                      else "it reported done but merged no tests of its own")
            ctx.log.ours("spot_check", f"{uid}: {'pass' if ok else 'MISMATCH'} · {detail}"[:120], unit_id=uid,
                         passed=ok, claimed="done", detail=detail, tests=tests, recheck=cid in self.recheck)
            if not ok:
                ctx.log.ours("report_mismatch", f"{uid} reported done; spot check: {detail}"[:120], kind="spot_check",
                             claimed="done", actual=detail, unit_id=uid)
                self.og.update(uid, trust="low")

    def fix_targets(self, checks: list[dict], findings: list[dict]) -> dict[str, list[str]]:
        """Which child owns each failure: the file it names, else the done check's child, else the
        child with the most done checks (cross-cutting work goes to the biggest part)."""
        specs = self.specs
        dc_owner = {d.id: cid for cid, sp in specs.items() for d in sp.charter.done_checks}
        fallback = max(specs, key=lambda c: len(specs[c].charter.done_checks))
        out: dict[str, list[str]] = {}

        def owners_in(text: str) -> list[str]:
            hits = []
            for cid, sp in specs.items():
                for o in sp.owns:
                    n = o.rstrip("/")
                    mod = n[:-3].replace("/", ".") if n.endswith(".py") else None
                    if n and (n in text or (mod and mod in text)):
                        hits.append(cid)
                        break
            return hits
        for c in checks:
            if c["passed"]:
                continue
            text = f"{c.get('detail', '')}\n{c.get('output_tail', '')}"
            if c["name"] == "done_checks":
                for kind in ("missing", "failing", "skipped", "hollow"):
                    for dc in c.get(kind) or []:
                        out.setdefault(dc_owner.get(dc, fallback), []).append(f"done check {dc}: {kind}")
                continue
            for cid in owners_in(text) or [fallback]:
                out.setdefault(cid, []).append(f"{c['name']}: {c['detail']}")
        for f in findings:
            if f.get("severity") == "high":
                text = f"{f.get('what', '')} {f.get('evidence', '')}"
                for cid in owners_in(text) or [dc_owner.get(f.get("done_check"), fallback)]:
                    out.setdefault(cid, []).append(f"review: {f.get('what', '')} ({f.get('evidence', '')})")
        return out

    def run(self) -> tuple[bool, list[dict], list[dict], int]:
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from kernel.child import REGISTRY_FILE
        from kernel.guard import EscapeWatch
        from kernel.unit import UnitStatus
        from kernel.unit_runner import UnitStop
        ctx = self.ctx
        specs, why = self._contracts()
        if not specs:
            raise UnitStop(UnitStatus.failed, f"unfold: no valid interface registry ({why})")
        self.watch = EscapeWatch(ctx.sandbox.work, ctx.run_dir, ctx.log.path.parent, ctx.run_id,
                                 {"orggraph.json": self.og.matches_file, REGISTRY_FILE: self.registry.matches_file},
                                 skip=("children/",))
        ctx.escalate = self.propose
        ctx.slots = threading.Semaphore(int(self.cfg["max_workers_total"]))
        self._carve_shares(specs)
        lim = ctx.task.limits
        passed, checks, findings, rounds = False, [], [], 0
        with ThreadPoolExecutor(max_workers=max(1, len(specs))) as pool:
            try:
                failed = self._run_children(specs, pool)
                if failed:
                    ctx.cancel.set()
                    raise UnitStop(UnitStatus.failed, f"child unit(s) {', '.join(failed)} failed after "
                                                      f"{self.cfg['child_retries']} retry: "
                                                      f"{self.results[failed[0]].detail or ''}"[:300])
                self._spot_checks()
                for round_ in range(lim.integration_rounds + 1):
                    rounds = round_
                    self._verify(f"before audit {round_}")
                    passed, checks, findings = self.audit_fn(ctx, self.charter, round_)
                    self._verify(f"after audit {round_}")
                    if passed or round_ == lim.integration_rounds:
                        break
                    targets = self.fix_targets(checks, findings)
                    ctx.log.ours("integration_round", f"round {round_ + 1}: fix runs for "
                                                      f"{', '.join(targets)}"[:120], round=round_ + 1,
                                 fix_units=[{"unit_id": f"{ctx.unit_id}.{c}", "problems": p} for c, p in targets.items()])
                    fixes = [self._respec(self.specs[c], "The parent's whole-result audit failed on your part:\n" +
                                          "\n".join(f"- {x}" for x in p) + "\nFix it in your own paths and run "
                                          "the tests.", mode="execute") for c, p in targets.items()]
                    for sp in fixes:
                        sp.usd = round((ctx.ledger.left_usd() or 0) * (1 - self.cfg["parent_reserve"]) / len(fixes), 4) \
                            if ctx.ledger.left_usd() is not None else None
                        sp.charter.budget.usd = sp.usd
                    self.cfg["child_retries"] = 0  # a fix run that fails isn't retried: the next audit decides
                    self._run_children(fixes, pool)
            except BaseException as e:
                ctx.cancel.set()  # stopping the parent stops its children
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
                "renegotiated": sorted(self.renegotiated),
                "load": loadmeter.org_load(events, self.ctx.unit_id, self.decision.inputs)}
