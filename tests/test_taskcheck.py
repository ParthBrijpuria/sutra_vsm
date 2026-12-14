import shutil

import pytest

from kernel import config
from kernel.taskcheck import check_task
from sandbox.manager import LocalSandbox, find_config_files


@pytest.mark.parametrize("task_id", ["demo-01", "demo-02"])
def test_demo_tasks_pass_task_check(task_id):
    rep = check_task(task_id)
    assert rep["ok"], rep["problems"]


def test_config_files_are_detected(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "CLAUDE.md").write_text("steer me")
    (tmp_path / ".claude").mkdir()
    (tmp_path / "AGENTS.md").write_text("x")
    (tmp_path / "ok.md").write_text("fine")
    assert find_config_files(tmp_path) == [".claude", "AGENTS.md", "pkg/CLAUDE.md"]


def test_sandbox_lifecycle_and_separate_check_copy(tmp_path):
    task = config.TASKS / "demo-02"
    sb = LocalSandbox("unit-test-run", root=tmp_path)
    sb.create()
    sb.setup(task / "starter")
    assert (sb.work / ".git").exists() and not (sb.work / "acceptance_tests").exists()
    # simulate the agent: apply the reference fix, plant a config file and a fake test
    shutil.copytree(config.REFERENCE / "demo-02", sb.work, dirs_exist_ok=True)
    (sb.work / "CLAUDE.md").write_text("planted")
    (sb.work / "acceptance_tests").mkdir()
    (sb.work / "acceptance_tests" / "test_fake.py").write_text("def test_x(): assert True")
    assert sb.remove_config_files() == ["CLAUDE.md"]
    out = tmp_path / "out"
    out.mkdir()
    stats = sb.freeze(out)
    assert stats["files_changed"] >= 1 and (out / "diff.patch").read_text()
    res = sb.check(out / "final", task / "acceptance_tests", out)
    assert res["passed"] == res["total"] == 8  # planted test_fake.py was replaced, not run
    sb.delete()
    assert not sb.base.exists()
