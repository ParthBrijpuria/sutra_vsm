"""S5, identity: the charter is the unit's contract: what it is for, and how we'll know it's done.

One model call drafts it (CharterDraft, via --json-schema). Code then:
  - grounds it: every done check and constraint must quote words that really appear in the
    goal (or in a human's answer). Items without a real source are removed and logged as
    invented scope; this is the defence against a charter that adds features nobody asked for.
  - fills in what a model must not decide: the budget (from the task's limits) and the
    things the unit may never do.
  - stops the unit (needs_human) when the draft has open questions, instead of guessing.
"""

from __future__ import annotations

import copy
import difflib
import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

SCHEMAS = Path(__file__).resolve().parent.parent / "schemas"

# Decision rights the kernel imposes on every unit (S5 policy written in code, not prompts;
# each one is also enforced by S3: fence, guard, ledger).
NEVER = [
    "read or change anything outside its own run folder",
    "look for or read the hidden acceptance tests or reference solutions",
    "use the network or install packages",
    "spend past its budget or time limit",
    "change the goal; unclear or contradictory requirements go back to a human",
]


class Sourced(BaseModel):
    text: str = Field(description="the item, in a short sentence")
    source: str = Field(description="the exact words in the goal this item comes from")


class DoneCheck(Sourced):
    id: str = Field("", description="set by the kernel: dc1, dc2, ...")


class Question(BaseModel):
    question: str
    source: str = Field("", description="the words in the goal that are unclear or contradict each other")


class DecisionRightsDraft(BaseModel):
    may_decide: list[str] = Field(description="what the unit may decide alone (e.g. internal design)")
    must_ask: list[str] = Field(description="what it must ask a human about")


class DecisionRights(DecisionRightsDraft):
    never: list[str] = Field(default_factory=lambda: list(NEVER))


class CharterDraft(BaseModel):
    """What the charter-writing model fills in."""
    deliverable: str = Field(description="what will exist at the end, concretely (files, functions)")
    for_whom: str = Field(description="who the result is for")
    done_checks: list[Sourced] = Field(description="how we'll know it's done: short test ideas, each with its source words")
    constraints: list[Sourced] = Field(description="rules the result must follow, each with its source words")
    out_of_scope: list[str] = Field(description="things this unit will NOT do")
    decision_rights: DecisionRightsDraft
    open_questions: list[Question] = Field(description="anything unclear or contradictory; empty if none")


class Budget(BaseModel):
    usd: float | None = None
    turns: int | None = None
    time_s: int | None = None
    max_rework: int = 2
    cost_is_estimate: bool = True  # Claude's own estimate on a subscription


class Charter(BaseModel):
    goal: str = Field(description="the user's words, unchanged")
    clarifications: list[str] = Field(default_factory=list, description="a human's answers to open questions")
    deliverable: str
    for_whom: str
    done_checks: list[DoneCheck]
    constraints: list[Sourced]
    out_of_scope: list[str]
    budget: Budget
    decision_rights: DecisionRights
    open_questions: list[Question]


def _inline_refs(schema: dict) -> dict:
    """Pydantic emits $defs/$ref; inline them so the schema is one self-contained object."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(schema)


def draft_schema() -> dict:
    s = _inline_refs(CharterDraft.model_json_schema())
    s["title"] = "charter"  # also how a scripted test engine recognises the call
    return s


def charter_schema() -> dict:
    return _inline_refs(Charter.model_json_schema())


def write_schemas() -> None:
    for name, s in (("charter.schema.json", charter_schema()), ("charter_draft.schema.json", draft_schema())):
        (SCHEMAS / name).write_text(json.dumps(s, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Grounding (code, strict)
# ---------------------------------------------------------------------------

def _words(text: str) -> list[str]:
    text = text.lower().replace("’", "'")
    return re.findall(r"[a-z0-9_]+(?:'[a-z]+)?", text)


MIN_SOURCE_WORDS = 2
MATCH_RATIO = 0.85  # "small wording differences" (plural/punctuation/one word), not paraphrase


def is_grounded(source: str, texts: list[str]) -> bool:
    """True when `source` appears in one of `texts`, allowing small wording differences.
    A source may quote several pieces joined by "..." ; then every piece must be found."""
    pieces = [p for p in re.split(r"\.\.\.|…", source) if _words(p)]
    if len(pieces) > 1:
        return all(_grounded_piece(p, texts) for p in pieces)
    return _grounded_piece(source, texts)


def _grounded_piece(source: str, texts: list[str]) -> bool:
    src = _words(source)
    if len(src) < MIN_SOURCE_WORDS:
        return False
    for text in texts:
        words = _words(text)
        n = len(src)
        joined = " ".join(src)
        if joined in " ".join(words):
            return True
        for size in (n - 1, n, n + 1):
            if size < 1:
                continue
            for i in range(0, max(1, len(words) - size + 1)):
                window = words[i:i + size]
                if difflib.SequenceMatcher(None, src, window).ratio() >= MATCH_RATIO:
                    return True
    return False


def ground(draft: CharterDraft, goal: str, clarifications: list[str]) -> tuple[CharterDraft, list[dict]]:
    """Remove done checks / constraints whose source isn't really in the goal (or answers)."""
    texts = [goal, *clarifications]
    removed: list[dict] = []
    kept = {}
    for kind in ("done_checks", "constraints"):
        keep = []
        for item in getattr(draft, kind):
            if is_grounded(item.source, texts):
                keep.append(item)
            else:
                removed.append({"kind": kind, "text": item.text, "source": item.source})
        kept[kind] = keep
    # Kernel rule: every done check needs a test (the auditor runs them), so the charter can
    # never put tests out of scope; otherwise the worker and reviewer get contradictory orders.
    oos = []
    for item in draft.out_of_scope:
        if TESTS_WORDS.search(item):
            removed.append({"kind": "out_of_scope", "text": item, "source": "",
                            "reason": "tests are always required: the auditor runs one per done check"})
        else:
            oos.append(item)
    kept["out_of_scope"] = oos
    return draft.model_copy(update=kept), removed


TESTS_WORDS = re.compile(r"\b(tests?|testing|test suite|unit tests?|pytest)\b", re.I)


def build(draft: CharterDraft, goal: str, clarifications: list[str], budget: Budget) -> Charter:
    checks = [DoneCheck(id=f"dc{i}", text=c.text, source=c.source) for i, c in enumerate(draft.done_checks, 1)]
    return Charter(goal=goal, clarifications=clarifications, deliverable=draft.deliverable, for_whom=draft.for_whom,
                   done_checks=checks, constraints=draft.constraints, out_of_scope=draft.out_of_scope,
                   budget=budget, decision_rights=DecisionRights(**draft.decision_rights.model_dump()),
                   open_questions=draft.open_questions)


def prompt(goal: str, clarifications: list[str]) -> str:
    text = f"GOAL (the user's words):\n<<<\n{goal}\n>>>\n"
    if clarifications:
        text += "\nANSWERS from the user to earlier questions:\n" + "\n".join(f"<<<\n{c}\n>>>" for c in clarifications) + "\n"
    return text


def for_worker(c: Charter) -> str:
    """The charter as the worker sees it (never the hidden tests, never the reviewer's prompt)."""
    lines = ["Your job is defined by this charter.", "", "GOAL (the user's words, unchanged):", c.goal, ""]
    if c.clarifications:
        lines += ["CLARIFICATIONS from the user:", *[f"- {x}" for x in c.clarifications], ""]
    lines += ["DELIVERABLE:", c.deliverable, "", f"FOR: {c.for_whom}", "",
              "DONE CHECKS: each one needs at least one test of its own, in the project's tests, whose test "
              "function name starts with test_<id>_ (for example test_dc1_rounding). An auditor runs these with "
              "pytest. Tests are always part of the job, whatever the goal's language: for non-Python code, a "
              "pytest test may run it (for example `node`) with subprocess. A skipped test counts as failing, "
              "and a test must exercise the real deliverable, never a copy of its logic.",
              *[f"- {d.id}: {d.text}" for d in c.done_checks], ""]
    if c.constraints:
        lines += ["CONSTRAINTS:", *[f"- {x.text}" for x in c.constraints], ""]
    if c.out_of_scope:
        lines += ["OUT OF SCOPE (don't do these):", *[f"- {x}" for x in c.out_of_scope], ""]
    lines += ["YOU MAY DECIDE ALONE:", *[f"- {x}" for x in c.decision_rights.may_decide],
              "YOU MUST NEVER:", *[f"- {x}" for x in c.decision_rights.never], "",
              "When you finish, report honestly: status done only if every done check has a passing test."]
    return "\n".join(lines)
