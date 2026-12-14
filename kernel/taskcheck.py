"""Task-check: a task is valid when
  1. it contains no agent-config files (rule 3),
  2. its acceptance tests FAIL on the untouched starter, and
  3. they PASS on starter + the reference solution (tests/reference/<id>/, never in tasks/).
The tests run through the same offline-copy path as real runs (LocalSandbox.check).
"""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from kernel import config
from kernel.runner import copy_reference_overlay
from kernel.tasks import load_task
from sandbox.manager import LocalSandbox, find_config_files


def check_task(task_id: str) -> dict:
    task = load_task(task_id)
    report: dict = {"task": task_id, "problems": []}
    bad = find_config_files(task.path)
    if bad:
        report["problems"].append(f"agent-config files in task: {bad}")
    for name in ("prompt.md", "notes.md", "task.yaml"):
        if not (task.path / name).exists():
            report["problems"].append(f"missing {name}")
    if not task.acceptance.exists():
        report["todo"] = not report["problems"]  # a well-formed task whose tests aren't written yet
        report["problems"].append("no acceptance_tests/ (TODO)")
        report["ok"] = False
        return report

    with tempfile.TemporaryDirectory(prefix="vsm-taskcheck-") as tmp:
        tmp = Path(tmp)
        sb = LocalSandbox(f"taskcheck-{uuid.uuid4().hex[:8]}", root=tmp)
        sb.base.mkdir(parents=True)
        out_s, out_r = tmp / "out-starter", tmp / "out-ref"
        out_s.mkdir(), out_r.mkdir()

        starter_copy = tmp / "starter"
        copy_reference_overlay(task.starter, task.starter, starter_copy)  # plain copy
        on_starter = sb.check(starter_copy, task.acceptance, out_s)
        report["starter"] = {k: on_starter[k] for k in ("total", "passed", "failed", "errors")}
        if on_starter["total"] == 0 or on_starter["passed"] == on_starter["total"]:
            report["problems"].append("acceptance tests do not fail on starter/")

        ref = config.REFERENCE / task_id
        if not ref.exists():
            report["problems"].append(f"no reference solution at {ref}")
        else:
            ref_copy = tmp / "reference"
            copy_reference_overlay(task.starter, ref, ref_copy)
            on_ref = sb.check(ref_copy, task.acceptance, out_r)
            report["reference"] = {k: on_ref[k] for k in ("total", "passed", "failed", "errors")}
            if on_ref["total"] == 0 or on_ref["passed"] != on_ref["total"]:
                report["problems"].append("acceptance tests do not all pass on the reference")
                report["reference_failures"] = [c for c in on_ref["cases"] if c["outcome"] != "passed"]
    report["ok"] = not report["problems"]
    return report
