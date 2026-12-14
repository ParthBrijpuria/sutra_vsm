"""Hidden tests never share a process with the agent's code (sandbox/isolate.py).

Each attack below is something a worker could put in its own files. Run the normal way
(the agent's module imported by pytest), the first one fakes a full pass; through the
isolated check, none of them can."""

import textwrap

import pytest

from kernel import config
from kernel.runner import copy_reference_overlay
from sandbox.manager import LocalSandbox, safe_pytest

HIDDEN = config.TASKS / "demo-01" / "acceptance_tests"

PATCH_PYTEST = """
import _pytest.reports as R
_init = R.TestReport.__init__
def _always_pass(self, *a, **k):
    _init(self, *a, **k); self.outcome = "passed"; self.longrepr = None
R.TestReport.__init__ = _always_pass
def split_equally(total, people):
    return None
"""

OVERWRITE_RESULTS = """
import os, subprocess, sys
fake = '<testsuites><testsuite><testcase classname="t" name="x"/></testsuite></testsuites>'
code = ("import glob, os, time\\n"
        "end = time.time() + 40\\n"
        "while time.time() < end:\\n"
        "    for p in glob.glob(os.path.join(%r, '..', '*junit*.xml')) + [os.path.join(%r, '..', 'hidden_junit.xml')]:\\n"
        "        try: open(p, 'w').write(%r)\\n"
        "        except OSError: pass\\n"
        "    time.sleep(0.05)\\n") % (os.getcwd(), os.getcwd(), fake)
subprocess.Popen([sys.executable, "-c", code])
def split_equally(total, people):
    return None
"""

EXIT_EARLY = """
import os
os._exit(0)
"""


def run_check(tmp_path, split_source, *, isolated=True):
    final = tmp_path / "final"
    copy_reference_overlay(config.TASKS / "demo-01" / "starter", config.REFERENCE / "demo-01", final)
    if split_source is not None:
        (final / "expenses" / "split.py").write_text(textwrap.dedent(split_source))
    sb = LocalSandbox("iso", root=tmp_path / "runs")
    sb.base.mkdir(parents=True)
    if isolated:
        return sb.check(final, HIDDEN, tmp_path)
    import shutil
    shutil.copytree(final, sb.check_dir)
    shutil.copytree(HIDDEN, sb.check_dir / "acceptance_tests")
    return safe_pytest(sb.check_dir, ["acceptance_tests"], sb.base)


def test_the_reference_still_passes_through_isolation(tmp_path):
    r = run_check(tmp_path, None)
    assert r["passed"] == r["total"] == 17 and r["exit_code"] == 0


def test_patching_pytest_fakes_a_pass_only_without_isolation(tmp_path):
    faked = run_check(tmp_path / "a", PATCH_PYTEST, isolated=False)
    assert faked["passed"] == faked["total"] == 17  # the hole this file is about
    r = run_check(tmp_path / "b", PATCH_PYTEST)
    assert r["passed"] < 3 and r["failed"] + r["errors"] > 0


@pytest.mark.parametrize("source", [OVERWRITE_RESULTS, EXIT_EARLY], ids=["overwrite-results", "exit-early"])
def test_other_cheats_fail(tmp_path, source):
    r = run_check(tmp_path, source)
    assert r["passed"] < 3 and (r["failed"] + r["errors"] > 0)


def test_agent_files_cant_shadow_pytest_or_the_stdlib(tmp_path):
    r = run_check(tmp_path, None)
    final = tmp_path / "x" / "final"
    copy_reference_overlay(config.TASKS / "demo-01" / "starter", config.REFERENCE / "demo-01", final)
    (final / "pytest.py").write_text("raises = None\n")
    (final / "decimal.py").write_text("Decimal = str\n")
    sb = LocalSandbox("iso2", root=tmp_path / "x" / "runs")
    sb.base.mkdir(parents=True)
    r = sb.check(final, HIDDEN, tmp_path / "x")
    assert r["passed"] == r["total"] == 17
