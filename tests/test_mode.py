"""Stage 2, step 1: execute or delegate, by an inspectable rule (kernel/mode.py)."""

from __future__ import annotations

import pytest

from kernel import mode
from kernel.tasks import load_task


def charter(n_checks: int, files: list[str] = ()) -> dict:
    return {"transformation": "a thing" + "".join(f", with `{f}`" for f in files),
            "done_checks": [{"id": f"dc{i}", "text": f"check {i}", "source_trace": "goal words"}
                            for i in range(n_checks)],
            "constraints": []}


def test_many_checks_alone_do_not_delegate():  # demo-01: 11 checks, one small function
    c = mode.choose("auto", "tiny", charter(11, ["expenses/split.py"]))
    assert c.mode == "execute" and "1 file named (< 3)" in c.reason
    assert c.inputs["done_checks"] == 11 and c.inputs["files_named"] == ["expenses/split.py"]


@pytest.mark.parametrize("size", ["medium", "large"])
def test_big_tasks_are_candidates(size):
    c = mode.choose("auto", size, charter(3))
    assert c.candidate and size in c.reason


def test_many_checks_across_many_files_make_a_candidate():
    c = mode.choose("auto", "unknown", charter(9, ["api/routes.py", "db/models.py", "web/index.html"]))
    assert c.candidate and "9 done checks across 3 files" in c.reason


def test_forced_modes_skip_the_rule():
    assert mode.choose("execute", "large", charter(20)).mode == "execute"
    assert mode.choose("delegate", "tiny", charter(1)).candidate
    with pytest.raises(ValueError):
        mode.choose("sometimes", "tiny", charter(1))


def test_after_the_planner():
    cand = mode.choose("auto", "large", charter(3))
    assert mode.after_plan(cand, True, 3).mode == "delegate"
    narrow = mode.after_plan(cand, True, 1)
    assert narrow.mode == "execute" and "no parallel parts" in narrow.reason
    assert mode.after_plan(cand, False, 0, "cycle T1 -> T2").mode == "execute"
    forced = mode.choose("delegate", "tiny", charter(1))
    assert mode.after_plan(forced, True, 1).mode == "delegate"  # asked for: a chain is still delegated


def test_named_files_finds_files_and_backticked_modules():
    texts = ["`sharing.ledger` parses money in sharing/money.py and writes report.json; see e.g. the docs",
             "index.html and app.js"]
    assert mode.named_files(texts) == ["app.js", "index.html", "report.json", "sharing.ledger", "sharing/money.py"]


def test_demo_sizes_drive_auto():
    assert load_task("demo-01").size == "tiny" and load_task("demo-04").size == "large"
    assert load_task("demo-04").limits.max_tasks == 8
