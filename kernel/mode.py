"""Stage 2, step 1: execute or delegate. A plain rule, logged with its inputs (work_mode_chosen).

    execute   one worker does the whole job (Stage 1)
    delegate  a planner splits the job into tasks; workers run them in parallel; the unit decides

`auto` makes the job a *delegate candidate* when it is big:
  - the task says size medium or large, or
  - the charter has at least `delegate_min_checks` done checks AND names at least 3 separate
    files or modules.
A candidate is only delegated if the planner then finds parts that can run side by side
(graph width >= 2); otherwise the unit executes ("no parallel parts"). Many done checks on
their own don't count: demo-01 has 11 for one small function.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

MODES = ("execute", "delegate", "auto")
BIG_SIZES = {"medium", "large"}
MIN_FILES = 3

# file names (with an extension we know) and dotted module paths written in backticks
_FILE = re.compile(r"(?<![\w/.-])((?:[\w-]+/)*[\w-]+\.(?:py|js|mjs|ts|tsx|jsx|html|css|json|ya?ml|toml|md|sql|sh))\b")
_MODULE = re.compile(r"`([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+)`")


def named_files(texts: list[str]) -> list[str]:
    """Separate files or modules the charter names (inspectable: listed in the event)."""
    found: set[str] = set()
    for t in texts:
        found |= {m.lower() for m in _FILE.findall(t or "")}
        for m in _MODULE.findall(t or ""):
            parts = m.split(".")
            if parts[-1] not in {"py", "js", "ts", "md"}:  # not a file name we already counted
                found.add(m.lower())
    return sorted(found)


def charter_texts(charter: dict) -> list[str]:
    out = [charter.get("transformation") or charter.get("deliverable") or ""]
    for d in charter.get("done_checks") or []:
        out += [d.get("text") or d.get("test_idea") or "", d.get("source_trace") or d.get("source") or ""]
    for c in charter.get("constraints") or []:
        out += [c.get("text") or "", c.get("source_trace") or c.get("source") or ""]
    return out


@dataclass
class Choice:
    mode: str  # execute | delegate (after the planner) ; "candidate" before it
    reason: str
    requested: str
    inputs: dict = field(default_factory=dict)

    @property
    def candidate(self) -> bool:
        return self.mode == "candidate"

    def as_event(self) -> dict:
        return asdict(self)


def choose(requested: str, size: str | None, charter: dict, min_checks: int = 8) -> Choice:
    """Before planning. Returns execute, delegate (forced), or candidate (auto, big job)."""
    if requested not in MODES:
        raise ValueError(f"mode must be one of {MODES}, not {requested!r}")
    files = named_files(charter_texts(charter))
    checks = len(charter.get("done_checks") or [])
    inputs = {"size": size, "done_checks": checks, "files_named": files, "min_checks": min_checks,
              "min_files": MIN_FILES}
    if requested == "execute":
        return Choice("execute", "asked for execute", requested, inputs)
    if requested == "delegate":
        return Choice("candidate", "asked for delegate", requested, inputs)
    if size in BIG_SIZES:
        return Choice("candidate", f"the task is {size}", requested, inputs)
    if checks >= min_checks and len(files) >= MIN_FILES:
        return Choice("candidate", f"{checks} done checks across {len(files)} files", requested, inputs)
    why = [f"size {size or 'unknown'}"]
    why.append(f"{checks} done check{'s' * (checks != 1)}" + (f" (< {min_checks})" if checks < min_checks else ""))
    why.append(f"{len(files)} file{'s' * (len(files) != 1)} named" + (f" (< {MIN_FILES})" if len(files) < MIN_FILES
                                                                        else ""))
    return Choice("execute", "small job: " + ", ".join(why), requested, inputs)


def after_plan(choice: Choice, plan_ok: bool, width: int, problem: str | None = None) -> Choice:
    """The final choice once the planner has answered (only for candidates)."""
    inputs = {**choice.inputs, "plan_valid": plan_ok, "graph_width": width}
    if not plan_ok:
        return Choice("execute", f"{choice.reason}, but no valid plan ({problem or 'invalid'}): one worker does it",
                      choice.requested, inputs)
    if width < 2 and choice.requested == "auto":
        return Choice("execute", f"{choice.reason}, but the planner found no parallel parts (width {width})",
                      choice.requested, inputs)
    return Choice("delegate", f"{choice.reason}; plan has width {width}", choice.requested, inputs)
