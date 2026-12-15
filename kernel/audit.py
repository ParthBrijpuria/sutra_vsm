"""S3*, audit: check what really happened, not what the worker says.

Two parts, neither of which sees the worker's reasoning:
  1. Code checks (they carry the most weight), on a clean copy of the work:
       own_tests    the project's own tests pass (safe pytest: agent files can't fake it)
       js_tests     (when the project has *.test.mjs / *.test.js) `node --test` passes on them
       done_checks  every done check has at least one passing test named test_<id>_... (a JS test:
                    its name contains the id, "dc3 ..."), and those tests FAIL once the deliverable
                    is emptied (else they test nothing: `assert True`, import-only tests, tests of
                    a copy of the logic) and don't just read a shipped file as text and check that
                    strings exist in it (hollow, text-only: run 62fd9a8d)
       imports      every changed module imports
       scope        changed files stay inside the run folder, and no agent-config files
  2. A fresh reviewer: a new model session that sees only the charter, the final files and the
     diff (never the transcript) and lists gaps as structured findings.
Verdict: pass = all code checks pass and no high-severity finding.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path, PurePosixPath

from kernel.charter import Charter
from sandbox.manager import CONFIG_NAMES, import_check, js_test_files, safe_node_test, safe_pytest

REVIEW_SCHEMA = {
    "title": "review",
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "what": {"type": "string", "description": "the gap between the charter and the result"},
                    "evidence": {"type": "string", "description": "file/line or diff hunk that shows it"},
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "done_check": {"type": "string", "description": "the done check id it concerns, or ''"},
                },
                "required": ["what", "evidence", "severity"],
            },
        },
        "summary": {"type": "string"},
    },
    "required": ["findings", "summary"],
}
MAX_DIFF_CHARS = 60_000


def _module_name(path: str) -> str | None:
    p = PurePosixPath(path)
    if p.suffix != ".py" or any(part.startswith(".") for part in p.parts):
        return None
    if p.name.startswith("test_") or "tests" in p.parts or p.name in ("conftest.py", "setup.py"):
        return None
    parts = list(p.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or not all(re.fullmatch(r"[A-Za-z_]\w*", x) for x in parts):
        return None
    return ".".join(parts)


def is_test_file(path: str) -> bool:
    parts = PurePosixPath(path).parts
    name = parts[-1]
    return (any(p in ("tests", "test") for p in parts[:-1]) or name.startswith("test_")
            or name.endswith(("_test.py", ".test.js", ".spec.js", ".test.mjs", ".spec.mjs")) or name == "conftest.py")


def dc_pattern(dc: str, js: bool = False) -> str:
    """A done check's test, by name: pytest's test_dc3_...; a JS test ("<file>::<suite> > <name>")
    whose name contains the id as a word: "dc3: today button", "dc3_today", "[dc3] today"."""
    if js:
        return rf"::(.*[^a-z0-9])?{dc}([^0-9].*)?$"
    return rf"(^|::|\.)test_{dc}(_|$|\[)"


def dc_cases(tests: dict | None, dc: str, js: bool = False) -> list[dict]:
    if not tests:
        return []
    return [c for c in tests["cases"] if re.search(dc_pattern(dc, js), c["name"], re.I)]


def run_js_tests(copy_dir, scratch, name: str = "node") -> dict | None:
    """`node --test` on the project's JS tests (sandbox/manager.safe_node_test), or None if it has none."""
    files = js_test_files(Path(copy_dir))
    return safe_node_test(Path(copy_dir), files, Path(scratch), name=name) if files else None


def hollow_tests(copy_dir, scratch, changed: list[str], dc_ids: list[str], js: bool = False) -> list[str]:
    """Done checks whose tests still pass after every changed non-test file is emptied.
    A test that really exercises the deliverable can't survive that. `js`: rerun the JS tests too."""
    deliverable = [p for p in changed if not is_test_file(p) and (Path(copy_dir) / p).is_file()]
    blank = Path(scratch) / "blanked"
    shutil.rmtree(blank, ignore_errors=True)
    shutil.copytree(copy_dir, blank)
    for p in deliverable:
        (blank / p).write_bytes(b"")
    tests = safe_pytest(blank, ["."], Path(scratch), name="blanked",
                        extra_args=["-k", "test_dc", "--continue-on-collection-errors"])
    jtests = run_js_tests(blank, scratch, name="blanked_node") if js else None
    hollow = []
    for dc in dc_ids:
        mine = dc_cases(tests, dc) + dc_cases(jtests, dc, js=True)
        if mine and all(c["outcome"] == "passed" for c in mine):
            hollow.append(dc)
    shutil.rmtree(blank, ignore_errors=True)
    return hollow


# --- hollow, text-only: a test that reads a shipped file as text and checks strings exist ----
TEXT_EXTS = (".js", ".mjs", ".html", ".htm", ".css", ".py")
_STRING_CALLS = {"search", "match", "fullmatch", "findall", "finditer", "count", "find", "index", "rfind",
                 "startswith", "endswith", "includes", "contains"}
_EXEC_CALLS = {"run", "check_output", "check_call", "call", "Popen", "system", "exec", "eval", "import_module",
               "run_path", "run_module", "spec_from_file_location", "exec_module"}
_SAFE_FIXTURES = {"tmp_path", "tmp_path_factory", "tmpdir", "capsys", "capfd", "caplog", "monkeypatch", "request"}


def _shipped(copy_dir, deliverable: list[str]) -> dict[str, str]:
    """basename -> path of the shipped text files a test could read (non-test, a source/page type)."""
    out = {}
    for p in deliverable:
        if p.lower().endswith(TEXT_EXTS) and not is_test_file(p) and (Path(copy_dir) / p).is_file():
            out.setdefault(PurePosixPath(p).name, p)
    return out


def _named_file(consts: list[str], shipped: dict[str, str]) -> str | None:
    for c in consts:
        base = PurePosixPath(c.replace("\\", "/")).name
        if base in shipped:
            return shipped[base]
    return None


def _consts(node, assigns: dict) -> list[str]:
    """String constants in an expression, following module-level names one step (APP = ROOT / "app.js")."""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
        elif isinstance(n, ast.Name) and n.id in assigns:
            out += [m.value for m in ast.walk(assigns[n.id]) if isinstance(m, ast.Constant) and isinstance(m.value, str)]
    return out


def _is_read(n) -> bool:
    return isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Name) and n.func.id == "open") or
        (isinstance(n.func, ast.Attribute) and n.func.attr in ("read_text", "read_bytes", "open", "read")))


def _call_name(n) -> str | None:
    f = n.func if isinstance(n, ast.Call) else None
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def _string_assert(test) -> str | None:
    """"exists" for an assert that a string/id/pattern is in the text, "absent" for one that it isn't
    (`"requests" not in src`: a real static check of a constraint), None for any other assert."""
    if isinstance(test, ast.BoolOp):
        kinds = [_string_assert(v) for v in test.values]
        return None if None in kinds else "exists" if "exists" in kinds else "absent"
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return "absent" if _string_assert(test.operand) else None
    if isinstance(test, ast.Compare) and all(isinstance(op, ast.NotIn) for op in test.ops):
        return "absent"
    for n in ast.walk(test):
        if isinstance(n, ast.Compare) and any(isinstance(op, ast.In) for op in n.ops):
            return "exists"
        if isinstance(n, ast.Call) and _call_name(n) in _STRING_CALLS:
            return "exists"
    return None


def text_only_py(source: str, shipped: dict[str, str], modules: set[str]) -> dict[str, str]:
    """{test function name: shipped file} for the test_* functions of one Python test file that read a
    shipped file as text and only assert that strings exist in it: they open/read_text the file, every
    assert is a membership/regex/count check, and they neither import the deliverable nor run anything."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    assigns, helpers, deliv_names = {}, {}, set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    assigns[t.id] = node.value
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            deliv_names |= _deliverable_imports(node, modules)
    reads_at = {}  # a module-level name or helper function that holds/returns a shipped file's text
    for name, value in assigns.items():
        if any(_is_read(n) for n in ast.walk(value)) and (f := _named_file(_consts(value, assigns), shipped)):
            reads_at[name] = f
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("test"):
            helpers[node.name] = node
            if any(_is_read(n) for n in ast.walk(node)) and (f := _named_file(_consts(node, assigns), shipped)):
                reads_at[node.name] = f
    out = {}
    for node in tree.body:
        if not (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")):
            continue
        if any(a.arg not in _SAFE_FIXTURES for a in node.args.args):  # a fixture may run the deliverable
            continue
        walked = list(ast.walk(node))
        names = {n.id for n in walked if isinstance(n, ast.Name)}
        if names & deliv_names:
            continue
        if any(isinstance(n, (ast.Import, ast.ImportFrom)) and _deliverable_imports(n, modules) for n in walked):
            continue
        if any(isinstance(n, ast.Call) and _call_name(n) in _EXEC_CALLS for n in walked):
            continue
        if any(h in names and h not in reads_at for h in helpers):  # a helper that may run something: not sure
            continue
        read = _named_file(_consts(node, assigns), shipped) if any(_is_read(n) for n in walked) else None
        if read is None:
            read = next((reads_at[n] for n in sorted(names) if n in reads_at), None)
        asserts = [n for n in walked if isinstance(n, ast.Assert)]
        kinds = [_string_assert(a.test) for a in asserts]
        if read and asserts and None not in kinds and "exists" in kinds:
            out[node.name] = read
    return out


def _deliverable_imports(node, modules: set[str]) -> set[str]:
    """Names a module-level import binds to the deliverable's modules (empty if it imports none)."""
    def ours(mod: str) -> bool:
        return any(mod == m or mod.startswith(m + ".") or m.startswith(mod + ".") for m in modules)
    out = set()
    if isinstance(node, ast.Import):
        for a in node.names:
            if ours(a.name):
                out.add(a.asname or a.name.split(".")[0])
    elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0 and ours(node.module):
        out |= {a.asname or a.name for a in node.names}
    elif isinstance(node, ast.ImportFrom) and node.level:  # a relative import from the test's package
        out |= {a.asname or a.name for a in node.names}
    return out


_JS_TEST_NAME = re.compile(r"""\b(?:test|it)(?:\.\w+)?\(\s*(['"`])(.*?)\1""")
_JS_SPEC = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)(['"`])([^'"`]+)\1""")
_JS_READ = re.compile(r"\breadFile(?:Sync)?\s*\(")
_JS_EXEC = re.compile(r"\b(?:child_process|execSync|execFileSync|spawnSync|new\s+Function|eval\s*\(|vm\.|runInContext|"
                      r"runInNewContext|Script\s*\()")
_JS_STRING_ASSERT = re.compile(r"(?:^|[^!\w$.\])])[\w$]+(?:\.[\w$]+)*\.(?:includes|match|test|indexOf|search)\s*\(|"
                               r"(?:^|[^!\w$.])/[^/\n]+/[gimsuy]*\.test\s*\(|\bassert\.match\s*\(", re.M)  # a check that strings EXIST (not `!x.includes`)


def text_only_js(source: str, shipped: dict[str, str]) -> tuple[list[str], str] | None:
    """For one JS test file: (its test names, the shipped file) if it reads a shipped file with
    readFileSync, asserts with includes/match, and neither imports nor runs any shipped file."""
    specs = [m.group(2) for m in _JS_SPEC.finditer(source)]
    if any(PurePosixPath(s).name in shipped for s in specs if s.startswith((".", "/"))):
        return None
    if _JS_EXEC.search(source) or not _JS_READ.search(source) or not _JS_STRING_ASSERT.search(source):
        return None
    lits = [m.group(2) for m in re.finditer(r"""(['"`])([^'"`\n]+)\1""", source)]
    read = _named_file([x for x in lits if x not in specs], shipped)
    if read is None:
        return None
    return [m.group(2) for m in _JS_TEST_NAME.finditer(source)], read


def text_only_tests(copy_dir, deliverable: list[str], dc_ids: list[str]) -> dict[str, str]:
    """{done check: why} for done checks with a test that only reads a shipped file as text and checks
    that strings exist in it (no import, no execution): an AST scan of Python tests, a simple scan of
    JS tests. Nothing runs."""
    root = Path(copy_dir)
    shipped = _shipped(root, deliverable)
    if not shipped or not dc_ids:
        return {}
    modules = {m for p in deliverable if (m := _module_name(p))}
    found: list[tuple[str, str, str, bool]] = []  # (test id, test name, shipped file, js)
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if not p.is_file() or not is_test_file(rel) or any(x in rel.split("/") for x in (".git", "node_modules")):
            continue
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if rel.endswith(".py"):
            found += [(f"{rel}::{fn}", fn, f, False) for fn, f in text_only_py(src, shipped, modules).items()]
        elif rel.endswith((".mjs", ".js")):
            hit = text_only_js(src, shipped)
            if hit:
                found += [(f"{rel}::{name}", name, hit[1], True) for name in hit[0]]
    out = {}
    for dc in dc_ids:
        for tid, name, f, js in found:
            if re.search(dc_pattern(dc, js), f"x::{name}", re.I):
                out.setdefault(dc, f"{tid} reads {f} as text and only checks that strings exist")
    return out


def done_check_status(tests: dict, copy_dir, scratch, charter: Charter, changed: list[str],
                      js: dict | None | bool = True) -> dict:
    """The done_checks check from one pytest result (plus the JS tests' `node --test` result: `js`, or
    True to run them here when the project has any): every done check needs a passing test_<id> that
    depends on the deliverable (hollow tests caught: emptied deliverable, or text-only). Stage 3's spot
    checks reuse it."""
    if js is True:
        js = run_js_tests(copy_dir, scratch)
    js = js if isinstance(js, dict) and not js.get("node_missing") else None
    missing, failing, skipped = [], [], []
    for dc in charter.done_checks:
        mine = dc_cases(tests, dc.id) + dc_cases(js, dc.id, js=True)
        if not mine:
            missing.append(dc.id)
        elif all(c["outcome"] == "skipped" for c in mine):
            skipped.append(dc.id)
        elif any(c["outcome"] != "passed" for c in mine):
            failing.append(dc.id)
    passing = [dc.id for dc in charter.done_checks if dc.id not in missing + failing + skipped]
    hollow = hollow_tests(copy_dir, scratch, changed, passing, js=js is not None) if passing else []
    text_only = text_only_tests(copy_dir, changed, passing)
    hollow_why = {dc: "still passes with the deliverable emptied" for dc in hollow}
    hollow_why.update({dc: why for dc, why in text_only.items() if dc not in hollow_why})
    hollow = [dc.id for dc in charter.done_checks if dc.id in hollow_why]
    blanked = [dc for dc in hollow if dc not in text_only]
    texty = [dc for dc in hollow if dc in text_only]
    bad = missing or failing or skipped or hollow
    return {"name": "done_checks", "passed": not bad,
            "detail": "all done checks have passing tests that depend on the deliverable" if not bad else
            ("; ".join(x for x in (f"no test for {', '.join(missing)}" if missing else "",
                                  f"failing tests for {', '.join(failing)}" if failing else "",
                                  f"only skipped tests for {', '.join(skipped)}" if skipped else "",
                                  f"tests for {', '.join(blanked)} still pass with the deliverable emptied, "
                                  f"so they don't test it" if blanked else "",
                                  "; ".join(f"hollow {dc}: {text_only[dc]}" for dc in texty)) if x)),
            "missing": missing, "failing": failing, "skipped": skipped, "hollow": hollow, "hollow_why": hollow_why}


def owned_files(copy_dir, owns) -> list[str]:
    """Files in the copy that a unit owns (a path, or a folder ending in /)."""
    root = Path(copy_dir)
    out = set()
    for o in owns or []:
        if o.endswith("/"):
            if (root / o).is_dir():
                out.update(p.relative_to(root).as_posix() for p in (root / o).rglob("*") if p.is_file())
        elif (root / o).is_file():
            out.add(o)
    return sorted(out)


def code_checks(copy_dir, scratch, charter: Charter, changed: list[str], owns=()) -> list[dict]:
    """Return [{name, passed, detail, ...}] for the code checks (four, five with js_tests). `owns`: the unit's slice; files of it
    that it inherited unchanged (a split child starts from its parent's work) count as its deliverable too."""
    out: list[dict] = []
    tests = safe_pytest(copy_dir, ["."], scratch, name="audit")
    ran = tests["total"] > 0 and tests["exit_code"] is not None
    # skipped tests prove nothing: at least one must really pass, and none may fail
    ok = ran and tests["passed"] > 0 and tests["failed"] == 0 and tests["errors"] == 0
    detail = (f"{tests['passed']}/{tests['total']} passed" if ran else "no tests ran") + \
        (f", {tests['skipped']} skipped" if ran and tests.get("skipped") else "") + \
        ("; nothing actually passed" if ran and not tests["passed"] else "") + \
        (f"; failing: {', '.join(c['name'] for c in tests['cases'] if c['outcome'] in ('failed', 'error'))[:400]}"
         if ran and not ok else "")
    js = run_js_tests(copy_dir, scratch, name="audit_node")
    jcheck = js_check(js) if js is not None else None
    if not ran and jcheck is not None and tests["total"] == 0:  # a JavaScript-only project: its tests are node's
        ok, detail = jcheck["passed"], "no Python tests; the project's tests are JavaScript (js_tests)"
    out.append({"name": "own_tests", "passed": ok, "detail": detail,
                "counts": {k: tests[k] for k in ("total", "passed", "failed", "errors", "skipped")},
                "output_tail": tests["output_tail"][-1500:] if not ok else ""})
    if jcheck is not None:
        out.append(jcheck)

    deliverable = sorted({*changed, *owned_files(copy_dir, owns)})
    out.append(done_check_status(tests, copy_dir, scratch, charter, deliverable, js=js))

    mods = sorted({m for p in changed if (m := _module_name(p))})
    errors = {m: e for m, e in import_check(copy_dir, mods).items() if e}
    out.append({"name": "imports", "passed": not errors,
                "detail": f"{len(mods)} changed modules import" if not errors else
                "; ".join(f"{m}: {e}" for m, e in errors.items())[:600], "modules": mods})

    bad = [p for p in changed if p.startswith(("/", "../")) or ".." in PurePosixPath(p).parts
           or ":" in p or any(part in CONFIG_NAMES for part in PurePosixPath(p).parts)]
    out.append({"name": "scope", "passed": not bad,
                "detail": f"{len(changed)} changed files, all inside the run folder" if not bad else
                f"outside the allowed folder or agent config: {', '.join(bad)}", "files": changed})
    return out


def js_check(js: dict) -> dict:
    """The js_tests check from a safe_node_test result. node missing is a failure, never a silent pass."""
    if js.get("node_missing"):
        return {"name": "js_tests", "passed": False, "node_missing": True,
                "detail": "the project has JavaScript tests, but node is not installed, so they can't run",
                "counts": {k: js[k] for k in ("total", "passed", "failed", "errors", "skipped")}, "output_tail": ""}
    ran = js["total"] > 0 and js["exit_code"] is not None
    ok = ran and js["passed"] > 0 and js["failed"] == 0 and js["errors"] == 0
    detail = (f"node --test: {js['passed']}/{js['total']} passed" if ran else
              "node --test: no tests ran" + (" (timed out)" if js["exit_code"] is None else "")) + \
        (f", {js['skipped']} skipped" if ran and js.get("skipped") else "") + \
        (f"; failing: {', '.join(c['name'] for c in js['cases'] if c['outcome'] in ('failed', 'error'))[:400]}"
         if ran and not ok else "") + ("; results and exit code disagree" if js.get("inconsistent") else "")
    return {"name": "js_tests", "passed": ok, "detail": detail,
            "counts": {k: js[k] for k in ("total", "passed", "failed", "errors", "skipped")},
            "output_tail": js["output_tail"][-1500:] if not ok else ""}


def review_prompt(charter: Charter, patch: str) -> str:
    diff = patch if len(patch) <= MAX_DIFF_CHARS else patch[:MAX_DIFF_CHARS] + "\n… (diff truncated; read the files)"
    return ("CHARTER (the contract the work must meet):\n" + json.dumps(charter.model_dump(), indent=2) +
            "\n\nDIFF (all changes, against the starting files; the current folder holds the final files):\n" + diff +
            "\n\nHIGH, always: a done-check test that only reads a shipped file as text and checks that strings exist "
            "(no import, no run); a server endpoint a done check relies on that the shipped UI never calls.")


def verdict(checks: list[dict], findings: list[dict]) -> tuple[bool, list[str]]:
    reasons = [f"{c['name']}: {c['detail']}" for c in checks if not c["passed"]]
    reasons += [f"high: {f.get('what')}" for f in findings if f.get("severity") == "high"]
    return not reasons, reasons


def rework_prompt(round_: int, checks: list[dict], findings: list[dict]) -> str:
    lines = [f"An independent audit of your work failed (rework round {round_}). Fix these, then report again.", ""]
    failed = [c for c in checks if not c["passed"]]
    if failed:
        lines += ["CODE CHECKS THAT FAILED:", *[f"- {c['name']}: {c['detail']}" for c in failed], ""]
        tail = next((c.get("output_tail") for c in failed if c.get("output_tail")), "")
        if tail:
            lines += ["Test output (tail):", tail, ""]
    if findings:
        lines += ["REVIEWER FINDINGS:", *[f"- [{f.get('severity')}] {f.get('what')} (evidence: {f.get('evidence')})"
                                          for f in findings], ""]
    lines.append("Remember: every done check needs a passing test named test_<id>_...; stay inside the charter.")
    return "\n".join(lines)
