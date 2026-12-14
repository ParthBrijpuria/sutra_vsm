"""Run from the project root with the Stage 4 step 1 kernel."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from kernel import config, tasks, unit_runner
from kernel.functions import FunctionsTable
from tests.delegate_fakes import FakeEngine
from tests.stage4_fakes import TRI_GOAL, deep_config, tri_charter, tri_handlers
from ui.server.app import create_app


def run(tmp, patch):
    for name, path in (("LOGS", "logs"), ("RUNS", "runs"), ("DB", "index.sqlite")):
        patch.setattr(config, name, tmp / path)
    (tmp / "w").mkdir()
    patch.setattr(config, "guard_roots", lambda: [tmp / "w"])
    deep_config(patch)
    limits = tasks.TaskLimits
    patch.setattr(tasks, "TaskLimits", lambda **kw: limits(**{**kw, "max_budget_usd": 8, "delegate_min_checks": 2}))
    charter = tri_charter().model_dump(exclude={"goal", "budget", "clarifications"})
    engine = FakeEngine(config.LOGS, tri_handlers(charter=lambda *_: charter), {"worker_result": 0.2})
    patch.setattr(unit_runner, "make_engine", lambda name: engine)
    for key in ("path_commit", "project_commit"):
        patch.setattr(unit_runner.versions, key, lambda *_: {"commit": None, "dirty": True})
    out = unit_runner.run_unit(goal=TRI_GOAL, mode="auto")
    print(out.status, out.run_id)
    response = TestClient(create_app()).get(f"/api/runs/{out.run_id}")
    response.raise_for_status()
    return response.json()


def supplement(detail):
    """Synthetic regulation events until steps 3–7 land."""
    from datetime import datetime, timedelta

    events = detail["events"]
    base = events[-1]
    root = detail["unit"]["unit_id"]
    calc = root + ".c1"
    add = calc + ".c1"
    units = [e["data"] for e in events if e["type"] == "unit_created"]
    assert {u["unit_id"] for u in units} == {calc, root + ".c2", add, calc + ".c2"}

    def emit(uid, kind, **data):
        seq = events[-1]["seq"] + 1
        time = datetime.fromisoformat(base["time"]) + timedelta(seconds=seq - base["seq"])
        events.append({**base, "seq": seq, "time": time.isoformat(), "unit_id": uid,
                       "parent_unit_id": uid.rpartition(".")[0] or None, "type": kind,
                       "meaningful": True, "summary": kind.replace("_", " "), "data": data})

    table = FunctionsTable()
    table.add_unit(root, None)
    emit(root, "functions_table", version=table.version, rows=table.as_rows())
    for u in sorted(units, key=lambda u: u["depth"]):
        table.add_unit(u["unit_id"], u["parent_unit_id"], depth=u["depth"], may_unfold=u["unit_id"] == calc)
        emit(root, "functions_table", version=table.version, rows=table.as_rows())

    for n, purpose in enumerate(["registry", "review", "renegotiation", "review", "integration", "review"]):
        for depth, uid in enumerate([root, calc]):
            tokens = 1240 - depth * 310 + [0, 8, -12, 6, 0, 10][n]
            emit(uid, "parent_context", unit_id=uid, depth=depth, children=2,
                 purpose=purpose, prompt_tokens=tokens, tokens_in=tokens + 24)
        if n == 0:
            for i, (uid, kind, msg, action) in enumerate([
                (add, "blocked", "Missing arithmetic helper", "Use native operators"),
                (add, "unsafe_action", "Write outside calc/add/", "Denied write"),
                (add, "blocked", "Missing arithmetic helper", None),
                (calc, "budget_exhausted", "No review allowance left", "Reallocate reserve"),
            ], 1):
                aid = f"a{i}"
                emit(uid, "alarm_raised", alarm_id=aid, type=kind, unit_id=uid,
                     source="worker" if kind == "blocked" else "code", text=msg, suppressed=action is None)
                if action:
                    owner = table.owner_for(uid, "alarm_handling")
                    emit(uid, "alarm_routed", alarm_id=aid, to_unit=owner, level=owner.count("."),
                         rule=next(row for row in table.as_rows() if row["unit_id"] == owner))
                    emit(owner, "alarm_resolved", alarm_id=aid, by=owner, action=action)
        if n == 1:
            emit(add, "s4_triggered", unit_id=add, trigger="missing_dependency", events=["a1"])
            emit(add, "s4_proposal", unit_id=add, action="change_approach", n=1,
                 why="Arithmetic helper unavailable", details="Implement add using Python's + operator.")
            emit(add, "s5_decision", unit_id=add, subject="proposal", decision="accept",
                 rule="within_charter", detail="No new dependencies or budget needed.")
        if n == 3:
            emit(root, "s5_decision", unit_id=root, subject="charter", decision="human",
                 rule="goal_change", detail="Adding division would expand the original goal.")
    return detail


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, MonkeyPatch.context() as patch:
        detail = supplement(run(Path(tmp), patch))
    Path("ui/web/src/fixtures/stage4_recursive_run.json").write_text(json.dumps(detail, indent=1), encoding="utf-8")
