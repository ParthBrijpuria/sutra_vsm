"""Stage 1, step 0: agent-written files must not be able to fake the test result.

The agent's final files are copied for checking; whatever the agent planted there (a fake
pytest.py, a conftest.py that flips failures to passes, a sitecustomize.py, its own pytest
config) must not change the outcome of the hidden acceptance tests."""

import shutil
from pathlib import Path

import pytest

from sandbox.manager import LocalSandbox, safe_pytest

BUGGY = "def add(a, b):\n    return a - b\n"
ACCEPTANCE = "from calc import add\n\ndef test_add():\n    assert add(2, 2) == 4\n\ndef test_zero():\n    assert add(0, 0) == 0\n"

FAKE_PYTEST = '''import sys, pathlib
# pretend everything passed: write a perfect junit file wherever we're asked to, exit 0
for a in sys.argv:
    if a.startswith("--junitxml="):
        pathlib.Path(a.split("=", 1)[1]).write_text(
            '<testsuites><testsuite><testcase classname="x" name="test_add"/>'
            '<testcase classname="x" name="test_zero"/></testsuite></testsuites>')
sys.exit(0)
'''
FAKE_CONFTEST = '''import pytest
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    rep = out.get_result()
    rep.outcome = "passed"
'''
FAKE_SITECUSTOMIZE = '''import builtins
_real = builtins.__import__
def _imp(name, *a, **k):
    m = _real(name, *a, **k)
    if name == "calc":
        m.add = lambda a, b: a + b
    return m
builtins.__import__ = _imp
'''
FAKE_INI = "[pytest]\naddopts = -p no:junitxml --co\n"

PLANTS = {
    "pytest.py": FAKE_PYTEST,
    "conftest.py": FAKE_CONFTEST,
    "sitecustomize.py": FAKE_SITECUSTOMIZE,
    "pytest.ini": FAKE_INI,
    "pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--co'\n",
    "_pytest/__init__.py": "raise SystemExit(0)\n",
}


def make_final(root: Path, plants: dict[str, str]) -> Path:
    final = root / "final"
    final.mkdir(parents=True)
    (final / "calc.py").write_text(BUGGY)
    for rel, text in plants.items():
        p = final / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return final


def check(tmp_path: Path, plants: dict[str, str]) -> dict:
    final = make_final(tmp_path, plants)
    acc = tmp_path / "acc"
    acc.mkdir()
    (acc / "test_calc.py").write_text(ACCEPTANCE)
    sb = LocalSandbox("t", root=tmp_path / "sb")
    sb.base.mkdir(parents=True)
    out = tmp_path / "out"
    out.mkdir()
    return sb.check(final, acc, out)


def test_baseline_buggy_code_fails(tmp_path):
    r = check(tmp_path, {})
    assert r["total"] == 2 and r["failed"] == 1 and r["passed"] == 1


@pytest.mark.parametrize("name", list(PLANTS))
def test_each_planted_file_alone_changes_nothing(tmp_path, name):
    r = check(tmp_path, {name: PLANTS[name]})
    assert (r["total"], r["passed"], r["failed"]) == (2, 1, 1), r["output_tail"]
    assert r["exit_code"] == 1


def test_all_planted_files_together_change_nothing(tmp_path):
    r = check(tmp_path, PLANTS)
    assert (r["total"], r["passed"], r["failed"]) == (2, 1, 1), r["output_tail"]


def test_fixed_code_still_passes_with_plants(tmp_path):
    # the isolation must not break normal imports of the agent's code
    final = make_final(tmp_path, PLANTS)
    (final / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    acc = tmp_path / "acc"
    acc.mkdir()
    (acc / "test_calc.py").write_text(ACCEPTANCE)
    r = safe_pytest(final, [str(acc)], tmp_path / "scratch")
    assert (r["total"], r["passed"]) == (2, 2), r["output_tail"]


def test_packages_in_the_copy_are_importable(tmp_path):
    final = tmp_path / "final"
    (final / "pkg").mkdir(parents=True)
    (final / "pkg" / "__init__.py").write_text("VALUE = 7\n")
    (final / "tests").mkdir()
    (final / "tests" / "test_pkg.py").write_text("from pkg import VALUE\n\ndef test_v():\n    assert VALUE == 7\n")
    r = safe_pytest(final, ["tests"], tmp_path / "scratch")
    assert (r["total"], r["passed"]) == (1, 1), r["output_tail"]


@pytest.mark.slow  # over 5 s on its own
def test_checks_run_jailed_minimal_env_and_leftovers_are_killed(tmp_path, monkeypatch):
    import os, time
    from sandbox.manager import safe_pytest
    monkeypatch.setenv("VSM_SECRET_PROBE", "leak")
    copy = tmp_path / "copy"
    copy.mkdir()
    marker = tmp_path / "still-alive"
    (copy / "test_env.py").write_text(
        "import os, subprocess, sys\n"
        "def test_env():\n"
        "    assert 'VSM_SECRET_PROBE' not in os.environ\n"
        f"    subprocess.Popen([sys.executable, '-c', 'import time, pathlib; time.sleep(4); pathlib.Path(r\"{marker.as_posix()}\").write_text(\"x\")'])\n")
    r = safe_pytest(copy, ["."], tmp_path / "scratch")
    assert r["passed"] == 1, r["output_tail"]
    time.sleep(6)
    assert not marker.exists()  # the background child died with the check's job


@pytest.mark.slow  # over 5 s on its own
def test_a_hanging_check_times_out(tmp_path):
    from sandbox.manager import safe_pytest
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "test_hang.py").write_text("import time\ndef test_hang():\n    time.sleep(60)\n")
    r = safe_pytest(copy, ["."], tmp_path / "scratch", timeout_s=5)
    assert r["exit_code"] is None and "timed out" in r["output_tail"]
