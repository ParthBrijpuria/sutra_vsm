"""One mode, part A2: web apps' tests must test the shipped code (run 62fd9a8d).

- the audit runs `node --test` (sandbox/manager.safe_node_test) on the project's *.test.mjs;
  JS tests named for a done check (dc<N> in the name) count toward done-check coverage;
- node missing is a failed check, never a silent pass;
- a done-check test that only reads a shipped file as text and checks strings exist is hollow.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kernel import audit
from kernel.charter import Charter
from sandbox import manager

NODE = manager.node_path() is not None
needs_node = pytest.mark.skipif(not NODE, reason="node is not installed on this machine")


def charter(n: int = 2) -> Charter:
    return Charter.model_validate({
        "goal": "a calendar page", "transformation": "a calendar web page", "customer": "the user", "budget": {},
        "done_checks": [{"id": f"dc{i + 1}", "test_idea": f"check {i + 1}", "source_trace": "a calendar page"}
                        for i in range(n)],
        "constraints": [], "out_of_scope": [], "decision_rights": {"may_decide": [], "must_ask": []},
        "open_questions": []})


def write(root: Path, files: dict[str, str]) -> list[str]:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return sorted(files)


CAL = "export function nextDay(iso) {\n  const d = new Date(iso + 'T00:00:00Z');\n  d.setUTCDate(d.getUTCDate() + 1);\n" \
      "  return d.toISOString().slice(0, 10);\n}\nexport const label = (iso) => `day ${iso}`;\n"
REAL_JS_TEST = ("import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
                "import { nextDay, label } from '../static/cal.mjs';\n\n"
                "test('dc1: next day crosses the month', () => assert.equal(nextDay('2026-01-31'), '2026-02-01'));\n"
                "test('dc2 label names the day', () => assert.equal(label('2026-01-01'), 'day 2026-01-01'));\n")


# --- node --test through the sandbox -----------------------------------------------------

def test_js_test_files_are_found_by_name_and_folder(tmp_path):
    write(tmp_path, {"a.test.mjs": "", "web/b.test.js": "", "test/c.mjs": "", "tests/d.mjs": "", "static/app.mjs": "",
                     "node_modules/x/e.test.mjs": "", "tests/helper.js": ""})
    assert manager.js_test_files(tmp_path) == ["a.test.mjs", "test/c.mjs", "tests/d.mjs", "web/b.test.js"]


@needs_node
def test_safe_node_test_reports_each_case_with_its_file(tmp_path):
    work = tmp_path / "work"
    write(work, {"static/cal.mjs": CAL, "tests/cal.test.mjs": REAL_JS_TEST.replace("'2026-02-01'", "'2026-02-02'")})
    r = manager.safe_node_test(work, ["tests/cal.test.mjs"], tmp_path / "scratch")
    assert (r["total"], r["passed"], r["failed"]) == (2, 1, 1) and r["exit_code"] != 0
    assert {c["name"]: c["outcome"] for c in r["cases"]} == {
        "tests/cal.test.mjs::dc1: next day crosses the month": "failed",
        "tests/cal.test.mjs::dc2 label names the day": "passed"}
    assert not list(work.rglob("*.xml"))  # results are written outside the copy


@needs_node
def test_the_audit_runs_node_tests_and_counts_them_for_done_checks(tmp_path):
    work = tmp_path / "work"
    changed = write(work, {"static/cal.mjs": CAL, "tests/cal.test.mjs": REAL_JS_TEST})
    checks = {c["name"]: c for c in audit.code_checks(work, tmp_path / "scratch", charter(), changed)}
    assert checks["js_tests"]["passed"] and checks["js_tests"]["detail"] == "node --test: 2/2 passed"
    assert checks["own_tests"]["passed"]  # a JavaScript-only project: its tests are node's
    dc = checks["done_checks"]
    assert dc["passed"], dc["detail"]  # both covered by JS tests that import the shipped module (not hollow)


@needs_node
def test_a_failing_node_test_fails_the_audit_and_its_done_check(tmp_path):
    work = tmp_path / "work"
    changed = write(work, {"static/cal.mjs": CAL.replace("+ 1);", "+ 2);"), "tests/cal.test.mjs": REAL_JS_TEST})
    checks = {c["name"]: c for c in audit.code_checks(work, tmp_path / "scratch", charter(), changed)}
    assert not checks["js_tests"]["passed"] and "dc1: next day crosses the month" in checks["js_tests"]["detail"]
    assert checks["done_checks"]["failing"] == ["dc1"]


def test_node_missing_is_a_failed_check_not_a_silent_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(manager, "node_path", lambda: None)
    work = tmp_path / "work"
    changed = write(work, {"static/cal.mjs": CAL, "tests/cal.test.mjs": REAL_JS_TEST,
                           "tests/test_ok.py": "def test_dc9_other():\n    assert 1\n"})
    checks = {c["name"]: c for c in audit.code_checks(work, tmp_path / "scratch", charter(), changed)}
    assert checks["js_tests"]["passed"] is False and checks["js_tests"]["node_missing"] is True
    assert "node is not installed" in checks["js_tests"]["detail"]
    assert checks["done_checks"]["missing"] == ["dc1", "dc2"]  # the JS tests that would cover them never ran
    assert not audit.verdict(list(checks.values()), [])[0]


def test_no_js_tests_means_no_js_check(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(audit, "safe_node_test", lambda *a, **k: called.append(a))
    work = tmp_path / "work"
    changed = write(work, {"cal.py": "def f():\n    return 1\n",
                           "tests/test_cal.py": "from cal import f\n\ndef test_dc1_f():\n    assert f() == 1\n"})
    names = [c["name"] for c in audit.code_checks(work, tmp_path / "scratch", charter(1), changed)]
    assert names == ["own_tests", "done_checks", "imports", "scope"] and not called


# --- hollow: text-only tests ----------------------------------------------------------------

TEXT_PY = '''from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")


def test_dc1_references_all_element_ids():
    for i in ["calendar-grid", "today-btn"]:
        assert i in JS


def test_dc2_served_page_has_grid():
    html = open(ROOT / "static" / "index.html").read()
    assert "calendar-grid" in html and html.count("<div") >= 1
'''
REAL_PY = '''from cal.views import view_range


def test_dc1_week_range():
    assert view_range("week", "2026-01-07") == ("2026-01-05", "2026-01-11")
    assert "2026" in view_range("week", "2026-01-07")[0]


def test_dc2_runs_the_script():
    import subprocess
    out = subprocess.run(["node", "static/app.js"], capture_output=True, text=True)
    assert "grid" in open("static/app.js").read() and out
'''
VIEWS = ("import datetime as dt\n\n\ndef view_range(kind, day):\n    d = dt.date.fromisoformat(day)\n"
         "    start = d - dt.timedelta(days=d.weekday())\n    return (start.isoformat(), (start + dt.timedelta(days=6)).isoformat())\n")
APP = "const grid = document.getElementById('calendar-grid');\ndocument.getElementById('today-btn');\n"


def test_a_python_test_that_reads_a_shipped_file_as_text_is_hollow(tmp_path):
    files = {"static/app.js": APP, "static/index.html": '<div id="calendar-grid"></div>', "cal/__init__.py": "",
             "cal/views.py": VIEWS, "tests/test_client_js.py": TEXT_PY}
    changed = write(tmp_path, files)
    hits = audit.text_only_tests(tmp_path, changed, ["dc1", "dc2"])
    assert hits == {
        "dc1": "tests/test_client_js.py::test_dc1_references_all_element_ids reads static/app.js as text and "
               "only checks that strings exist",
        "dc2": "tests/test_client_js.py::test_dc2_served_page_has_grid reads static/index.html as text and only "
               "checks that strings exist"}


def test_tests_that_import_or_run_the_deliverable_are_not_text_only(tmp_path):
    changed = write(tmp_path, {"static/app.js": APP, "cal/__init__.py": "", "cal/views.py": VIEWS,
                               "tests/test_views.py": REAL_PY})
    assert audit.text_only_tests(tmp_path, changed, ["dc1", "dc2"]) == {}


def test_a_static_check_that_a_string_is_absent_is_not_text_only(tmp_path):
    """A constraint ("standard library only") is checked by reading the source: that's a real check."""
    changed = write(tmp_path, {"cal/__init__.py": "", "cal/views.py": VIEWS, "static/cal.mjs": CAL, "tests/test_deps.py":
                               "from pathlib import Path\n\n\ndef test_dc1_stdlib_only():\n"
                               "    src = Path('cal/views.py').read_text()\n"
                               "    assert 'import requests' not in src and not ('flask' in src)\n",
                               "tests/deps.test.mjs": "import test from 'node:test';\nimport assert from 'node:assert';\n"
                               "import { readFileSync } from 'node:fs';\n"
                               "test('dc2: no fetch', () => assert.ok(!readFileSync('static/cal.mjs', 'utf8').includes('fetch(')));\n"})
    assert audit.text_only_tests(tmp_path, changed, ["dc1", "dc2"]) == {}


def test_the_done_checks_check_flags_text_only_tests_even_when_emptying_the_file_breaks_them(tmp_path):
    work = tmp_path / "work"
    changed = write(work, {"static/app.js": APP, "static/index.html": '<div id="calendar-grid"></div>',
                           "tests/test_client_js.py": TEXT_PY})
    tests = manager.safe_pytest(work, ["."], tmp_path / "s1")
    dc = audit.done_check_status(tests, work, tmp_path / "s2", charter(), changed)
    assert not dc["passed"] and dc["hollow"] == ["dc1", "dc2"] and not dc["failing"]
    assert "reads static/app.js as text and only checks that strings exist" in dc["hollow_why"]["dc1"]
    assert "hollow dc1: tests/test_client_js.py::test_dc1_references_all_element_ids reads static/app.js" in dc["detail"]


TEXT_MJS = ("import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
            "import { readFileSync } from 'node:fs';\n\nconst src = readFileSync('static/cal.mjs', 'utf8');\n\n"
            "test('dc1: has nextDay', () => assert.ok(src.includes('export function nextDay')));\n"
            "test('dc2: has a label', () => assert.match(src, /label/));\n")


def test_an_mjs_test_that_reads_a_shipped_file_as_text_is_hollow(tmp_path):
    changed = write(tmp_path, {"static/cal.mjs": CAL, "tests/cal.test.mjs": TEXT_MJS})
    hits = audit.text_only_tests(tmp_path, changed, ["dc1", "dc2"])
    assert hits["dc1"] == "tests/cal.test.mjs::dc1: has nextDay reads static/cal.mjs as text and only checks " \
                          "that strings exist"
    assert set(hits) == {"dc1", "dc2"}
    imported = TEXT_MJS.replace("import { readFileSync } from 'node:fs';",
                                "import { readFileSync } from 'node:fs';\nimport { nextDay } from '../static/cal.mjs';")
    write(tmp_path, {"tests/cal.test.mjs": imported})
    assert audit.text_only_tests(tmp_path, changed, ["dc1", "dc2"]) == {}


@needs_node
def test_the_audit_flags_a_text_only_mjs_test_as_hollow(tmp_path):
    work = tmp_path / "work"
    changed = write(work, {"static/cal.mjs": CAL, "tests/cal.test.mjs": TEXT_MJS})
    checks = {c["name"]: c for c in audit.code_checks(work, tmp_path / "scratch", charter(), changed)}
    assert checks["js_tests"]["passed"]  # the tests pass...
    assert checks["done_checks"]["hollow"] == ["dc1", "dc2"]  # ...but test nothing


def test_the_reviewer_is_told_text_only_tests_and_uncalled_endpoints_are_high():
    role = (Path(__file__).resolve().parent.parent / "roles" / "reviewer.md").read_text(encoding="utf-8")
    assert "text-only test" in role.lower() and "never calls" in role
    prompt = audit.review_prompt(charter(1), "diff")
    assert "only reads a shipped file as text" in prompt and "shipped UI never calls" in prompt


@pytest.mark.parametrize("role", ["worker", "task_worker", "planner"])
def test_the_roles_ask_for_es_modules_tested_with_node_test(role):
    text = (Path(__file__).resolve().parent.parent / "roles" / f"{role}.md").read_text(encoding="utf-8")
    assert ".mjs" in text and "node --test" in text and "no npm" in text.replace("no npm install", "no npm")
