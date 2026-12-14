"""S3*, audit: check what really happened, not what the worker says.

Two parts, neither of which sees the worker's reasoning:
  1. Code checks (they carry the most weight), on a clean copy of the work:
       own_tests    the project's own tests pass (safe pytest: agent files can't fake it)
       done_checks  every done check has at least one passing test named test_<id>_..., and
                    those tests FAIL once the deliverable is emptied (else they test nothing:
                    `assert True`, import-only tests, tests of a copy of the logic)
       imports      every changed module imports
       scope        changed files stay inside the run folder, and no agent-config files
  2. A fresh reviewer: a new model session that sees only the charter, the final files and the
     diff (never the transcript) and lists gaps as structured findings.
Verdict: pass = all code checks pass and no high-severity finding.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path, PurePosixPath

from kernel.charter import Charter
from sandbox.manager import CONFIG_NAMES, import_check, safe_pytest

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
            or name.endswith(("_test.py", ".test.js", ".spec.js")) or name == "conftest.py")


def hollow_tests(copy_dir, scratch, changed: list[str], dc_ids: list[str]) -> list[str]:
    """Done checks whose tests still pass after every changed non-test file is emptied.
    A test that really exercises the deliverable can't survive that."""
    deliverable = [p for p in changed if not is_test_file(p) and (Path(copy_dir) / p).is_file()]
    blank = Path(scratch) / "blanked"
    shutil.rmtree(blank, ignore_errors=True)
    shutil.copytree(copy_dir, blank)
    for p in deliverable:
        (blank / p).write_bytes(b"")
    tests = safe_pytest(blank, ["."], Path(scratch), name="blanked",
                        extra_args=["-k", "test_dc", "--continue-on-collection-errors"])
    hollow = []
    for dc in dc_ids:
        mine = [c for c in tests["cases"] if re.search(rf"(^|::|\.)test_{dc}(_|$|\[)", c["name"], re.I)]
        if mine and all(c["outcome"] == "passed" for c in mine):
            hollow.append(dc)
    shutil.rmtree(blank, ignore_errors=True)
    return hollow


def done_check_status(tests: dict, copy_dir, scratch, charter: Charter, changed: list[str]) -> dict:
    """The done_checks check from one pytest result: every done check needs a passing test_<id>
    that depends on the deliverable (hollow tests caught). Stage 3's spot checks reuse it."""
    missing, failing, skipped = [], [], []
    for dc in charter.done_checks:
        mine = [c for c in tests["cases"] if re.search(rf"(^|::|\.)test_{dc.id}(_|$|\[)", c["name"], re.I)]
        if not mine:
            missing.append(dc.id)
        elif all(c["outcome"] == "skipped" for c in mine):
            skipped.append(dc.id)
        elif any(c["outcome"] != "passed" for c in mine):
            failing.append(dc.id)
    passing = [dc.id for dc in charter.done_checks if dc.id not in missing + failing + skipped]
    hollow = hollow_tests(copy_dir, scratch, changed, passing) if passing else []
    bad = missing or failing or skipped or hollow
    return {"name": "done_checks", "passed": not bad,
            "detail": "all done checks have passing tests that depend on the deliverable" if not bad else
            ("; ".join(x for x in (f"no test for {', '.join(missing)}" if missing else "",
                                  f"failing tests for {', '.join(failing)}" if failing else "",
                                  f"only skipped tests for {', '.join(skipped)}" if skipped else "",
                                  f"tests for {', '.join(hollow)} still pass with the deliverable emptied, "
                                  f"so they don't test it" if hollow else "") if x)),
            "missing": missing, "failing": failing, "skipped": skipped, "hollow": hollow}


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
    """Return [{name, passed, detail, ...}] for the four code checks. `owns`: the unit's slice; files of it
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
    out.append({"name": "own_tests", "passed": ok, "detail": detail,
                "counts": {k: tests[k] for k in ("total", "passed", "failed", "errors", "skipped")},
                "output_tail": tests["output_tail"][-1500:] if not ok else ""})

    deliverable = sorted({*changed, *owned_files(copy_dir, owns)})
    out.append(done_check_status(tests, copy_dir, scratch, charter, deliverable))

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


def review_prompt(charter: Charter, patch: str) -> str:
    diff = patch if len(patch) <= MAX_DIFF_CHARS else patch[:MAX_DIFF_CHARS] + "\n… (diff truncated; read the files)"
    return ("CHARTER (the contract the work must meet):\n" + json.dumps(charter.model_dump(), indent=2) +
            "\n\nDIFF (all changes, against the starting files; the current folder holds the final files):\n" + diff)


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
