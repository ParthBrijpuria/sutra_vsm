"""The upward report: what a parent unit will read in later stages.

Built from data, not from a model. The only model-written part is the 2-3 line summary,
which is the worker's own final summary (no extra call). If it disagrees with the checks,
the checks win: the report's status comes from the audit, and the mismatch is logged.
"""

from __future__ import annotations

from kernel.unit import UnitStatus


def compact(rep: dict, path: str | None = None) -> dict:
    """Stage 4 variety control: what a parent keeps of a child's report. Capped fields, counts and
    a pointer; never evidence bodies, transcripts or the child's own children's reports (the child
    summarises its subtree in `structure`, of which only counts come up)."""
    checks = [{"name": c.get("name"), "passed": c.get("passed"), "detail": str(c.get("detail") or "")[:160]}
              for c in (rep.get("checks") or [])[:8]]
    files = rep.get("changed_files") or []
    st = rep.get("structure") or {}
    return {"status": rep.get("status"), "summary": str(rep.get("summary") or "")[:300], "checks": checks,
            "open_issues": [str(x)[:200] for x in (rep.get("open_issues") or [])[:5]],
            "changed_files": files[:20], "changed_count": len(files), "spend": rep.get("spend"),
            "work_mode": rep.get("work_mode"),
            "subtree": {"children": len(st.get("children") or []), "chosen": st.get("chosen")} if st else None,
            "report": path}


def summary_mismatch(claimed: str | None, status: UnitStatus) -> str | None:
    """The worker's claim vs. what the checks found. None when they agree (or nothing was claimed)."""
    if claimed is None:
        return None
    if claimed == "done" and status != UnitStatus.done:
        return f"worker said done; checks say {status.value}"
    if claimed in ("failed", "need_help") and status == UnitStatus.done:
        return f"worker said {claimed}; checks passed"
    return None


def build(*, unit_id: str, run_id: str, status: UnitStatus, charter: dict | None, checks: list[dict],
          findings: list[dict], verdict_passed: bool | None, rounds: int, ledger: dict, worker: dict | None,
          questions: list[dict], evidence: dict, notes: list[str], delegation: dict | None = None,
          structure: dict | None = None, alarms: dict | None = None) -> dict:
    claimed = (worker or {}).get("status")
    mismatch = summary_mismatch(claimed, status)
    open_issues = [f"[{f.get('severity')}] {f.get('what')}" for f in findings] if status != UnitStatus.done else \
        [f"[{f.get('severity')}] {f.get('what')}" for f in findings if f.get("severity") != "low"]
    open_issues += [f"check {c['name']}: {c['detail']}" for c in checks if not c["passed"]]
    open_issues += notes
    return {
        "unit_id": unit_id, "run_id": run_id, "status": status.value,
        "charter": {"goal": (charter or {}).get("goal"),
                    "transformation": (charter or {}).get("transformation") or (charter or {}).get("deliverable"),
                    "customer": (charter or {}).get("customer") or (charter or {}).get("for_whom")}
        | {"done_checks": [f"{d['id']}: {d.get('test_idea') or d.get('text')}" for d in (charter or {}).get("done_checks", [])]},
        "checks": [{k: c[k] for k in ("name", "passed", "detail")} for c in checks],
        "audit": {"passed": verdict_passed, "rework_rounds": rounds, "findings": findings},
        "spend": ledger,
        "summary": (worker or {}).get("summary"),  # model-written (the worker's own words)
        "claimed_status": claimed,
        "claims": (worker or {}).get("claims", []),
        "summary_mismatch": mismatch,
        "open_issues": open_issues,
        "open_questions": questions,
        "evidence": evidence,
        **({"alarms": alarms} if alarms is not None else {}),
        "work_mode": "unfold" if structure else "delegate" if delegation else "execute",
        "delegation": delegation,
        "structure": structure,  # Stage 3: children, registry, renegotiations, load per unit  # Stage 2: tasks and outcomes, workers, time, proposals, load meter
    }
