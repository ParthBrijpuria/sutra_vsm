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

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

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
    model_config = ConfigDict(populate_by_name=True)
    # The plan's name is source_trace; Stage 1 charters said `source` (still loads).
    source_trace: str = Field(description="the exact words in the goal this item comes from",
                              validation_alias=AliasChoices("source_trace", "source"))


class DoneCheckDraft(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    # The brief's name: "a short test idea plus source". Old charters said `text`; still loads.
    test_idea: str = Field(description="a short test idea: what a test will check",
                           validation_alias=AliasChoices("test_idea", "text"))
    source_trace: str = Field(description="the exact words in the goal this check comes from",
                              validation_alias=AliasChoices("source_trace", "source"))


class DoneCheck(DoneCheckDraft):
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
    model_config = ConfigDict(populate_by_name=True)
    # The plan's names; Stage 1 drafts said deliverable / for_whom (still load).
    transformation: str = Field(description="what will exist at the end that doesn't now, concretely (files, functions)",
                                validation_alias=AliasChoices("transformation", "deliverable"))
    customer: str = Field(description="who the result is for", validation_alias=AliasChoices("customer", "for_whom"))
    done_checks: list[DoneCheckDraft] = Field(description="how we'll know it's done: short test ideas, each with its source words")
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
    model_config = ConfigDict(populate_by_name=True)
    transformation: str = Field(validation_alias=AliasChoices("transformation", "deliverable"))
    customer: str = Field(validation_alias=AliasChoices("customer", "for_whom"))
    done_checks: list[DoneCheck]
    constraints: list[Sourced]
    out_of_scope: list[str]
    budget: Budget
    decision_rights: DecisionRights
    open_questions: list[Question]
    actors: list[str] = Field(default_factory=list)
    suppliers: list[str] = Field(default_factory=list)
    owners: list[str] = Field(default_factory=list)
    interveners: list[str] = Field(default_factory=list)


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


LOCAL_SANDBOX = "local sandbox"


def ground_tascoi(charter: Charter, *, owner: str, actors: list[str], suppliers: list[str],
                  source_texts: list[str]) -> list[str]:
    """Check identity against the real assignments, contracts and source text."""
    problems = [f"owner {o!r} must be {owner!r}" for o in charter.owners if o != owner]
    problems.extend(f"unknown actor {a!r}" for a in charter.actors if a not in actors)
    problems.extend(f"unknown supplier {s!r}" for s in charter.suppliers
                    if s not in suppliers and not is_grounded(s, source_texts))
    constraint_sources = {c.source_trace for c in charter.constraints}
    problems.extend(f"unknown intervener {i!r}" for i in charter.interveners
                    if i != LOCAL_SANDBOX and (i not in constraint_sources or not is_grounded(i, source_texts)))
    return problems


def with_tascoi(charter: Charter, *, unit_id: str, owner: str, sources: list[str],
                suppliers: list[str], source_texts: list[str]) -> Charter:
    """Record the unit's assigned worker role, upstream inputs, owner and environment."""
    actors = [f"{unit_id}:worker"]
    interveners = [LOCAL_SANDBOX, *(c.source_trace for c in charter.constraints
                                    if is_grounded(c.source_trace, source_texts))]
    result = charter.model_copy(update={"actors": actors, "suppliers": list(dict.fromkeys([*sources, *suppliers])),
                                        "owners": [owner], "interveners": list(dict.fromkeys(interveners))})
    problems = ground_tascoi(result, owner=owner, actors=actors, suppliers=suppliers, source_texts=source_texts)
    if problems:
        raise ValueError(f"{unit_id}'s charter doesn't trace to its source: {problems[0]}")
    return result


# Words whose change flips the meaning. Wording may differ slightly elsewhere ("person" vs
# "people"), but never in these: "is empty" vs "is not empty", "rounded up" vs "rounded down".
NEGATIONS = {"not", "no", "never", "none", "nor", "neither", "without", "cannot", "can't", "don't", "doesn't",
             "isn't", "aren't", "won't", "shouldn't", "mustn't", "mustn", "couldn't", "wasn't", "weren't",
             "didn't", "hasn't", "haven't", "unless", "except"}
CRITICAL = NEGATIONS | {
    "up", "down", "more", "less", "fewer", "least", "most", "min", "max", "minimum", "maximum", "above", "below",
    "over", "under", "before", "after", "first", "last", "only", "all", "any", "every", "each", "always",
    "must", "may", "should", "optional", "required", "true", "false", "increase", "decrease", "ascending",
    "descending", "positive", "negative", "zero", "empty", "same", "different", "equal", "greater", "smaller",
    "higher", "lower", "earlier", "later", "inclusive", "exclusive"}


def _critical(words: list[str]) -> list[str]:
    return sorted(w for w in words if w in CRITICAL or any(ch.isdigit() for ch in w))


def _grounded_piece(source: str, texts: list[str]) -> bool:
    src = _words(source)
    if len(src) < MIN_SOURCE_WORDS:
        return False
    n = len(src)
    for text in texts:
        words = _words(text)
        for size in (n - 1, n, n + 1):
            if size < 1:
                continue
            for i in range(0, max(1, len(words) - size + 1)):
                window = words[i:i + size]
                if window != src and difflib.SequenceMatcher(None, src, window).ratio() < MATCH_RATIO:
                    continue
                if _critical(window) != _critical(src):
                    continue  # a meaning-changing word differs
                if any(w in NEGATIONS for w in words[max(0, i - 2):i]) and not any(w in NEGATIONS for w in src):
                    continue  # the quote leaves out a "not" right before it
                return True
    return False


REQUIREMENT = re.compile(r"\b(must|should|shall|needs?|has to|have to|required?|requires|make sure|ensure|"
                         r"always|never|only|don't|do not|can't|cannot|mustn't|should not|want|wants)\b")


def uncovered(draft: "CharterDraft", goal: str) -> list[str]:
    """Sentences of the goal that no done check or constraint quotes from (a dropped requirement
    shows up here). Short sentences (under 4 words) are greetings or context, not requirements."""
    sources = [_words(x.source_trace) for x in [*draft.done_checks, *draft.constraints]]
    sources += [_words(x) for x in draft.out_of_scope]  # a requirement it chose to rule out is covered too
    sources += [_words(q.source) for q in draft.open_questions]  # ... and so is one it asks about
    out = []
    for sent in re.split(r"(?<=[.!?])\s+|\n+|;\s+", goal):
        words = _words(sent)
        # Only sentences that state a requirement; context ("This is a small app.") is not one.
        if len(words) < 4 or not REQUIREMENT.search(" ".join(words)):
            continue
        joined = " " + " ".join(words) + " "
        if not any(len(src) >= MIN_SOURCE_WORDS and any(
                " " + " ".join(src[i:i + 2]) + " " in joined for i in range(len(src) - 1)) for src in sources):
            out.append(sent.strip())
    return out


def ground(draft: CharterDraft, goal: str, clarifications: list[str]) -> tuple[CharterDraft, list[dict]]:
    """Remove done checks / constraints whose source isn't really in the goal (or answers)."""
    texts = [goal, *clarifications]
    removed: list[dict] = []
    kept = {}
    for kind in ("done_checks", "constraints"):
        keep = []
        for item in getattr(draft, kind):
            text = item.test_idea if kind == "done_checks" else item.text
            # Only the quote is checked by code (exact up to small wording, never in meaning words).
            # Whether the item's own words say the same as its quote is judged by the reviewer, who
            # reads the goal: a word-count heuristic here removed real requirements (run e249df92).
            if not is_grounded(item.source_trace, texts):
                removed.append({"kind": kind, "text": text, "source_trace": item.source_trace,
                                "reason": "no real source"})
            else:
                keep.append(item)
        kept[kind] = keep
    # Kernel rule: every done check needs a test (the auditor runs them), so the charter can
    # never put tests out of scope; otherwise the worker and reviewer get contradictory orders.
    oos = []
    for item in draft.out_of_scope:
        if TESTS_WORDS.search(item):
            removed.append({"kind": "out_of_scope", "text": item, "source_trace": "",
                            "reason": "tests are always required: the auditor runs one per done check"})
        else:
            oos.append(item)
    kept["out_of_scope"] = oos
    return draft.model_copy(update=kept), removed


TESTS_WORDS = re.compile(r"\b(tests?|testing|test suite|unit tests?|pytest)\b", re.I)


def build(draft: CharterDraft, goal: str, clarifications: list[str], budget: Budget) -> Charter:
    checks = [DoneCheck(id=f"dc{i}", test_idea=c.test_idea, source_trace=c.source_trace)
              for i, c in enumerate(draft.done_checks, 1)]
    return Charter(goal=goal, clarifications=clarifications, transformation=draft.transformation, customer=draft.customer,
                   done_checks=checks, constraints=draft.constraints, out_of_scope=draft.out_of_scope,
                   budget=budget, decision_rights=DecisionRights(**draft.decision_rights.model_dump()),
                   open_questions=draft.open_questions)


def prompt(goal: str, clarifications: list[str]) -> str:
    text = f"GOAL (the user's words):\n<<<\n{goal}\n>>>\n"
    if clarifications:
        text += "\nANSWERS from the user to earlier questions:\n" + "\n".join(f"<<<\n{c}\n>>>" for c in clarifications) + "\n"
    return text


def repair_prompt(goal: str, clarifications: list[str], draft: "CharterDraft", problems: list[dict],
                  missing: list[str]) -> str:
    """One second chance before anything is dropped: a real requirement with a paraphrased
    quote used to be removed silently."""
    lines = [prompt(goal, clarifications), "Your draft had problems. Fix them and return the whole charter again.", ""]
    for p in problems:
        lines.append(f"- {p['kind']} item \"{p['text']}\" (source_trace \"{p['source_trace']}\"): {p['reason']}. "
                     "Quote the source word for word from the GOAL, and make the item say the same thing as "
                     "its source. If the goal doesn't ask for it, leave it out.")
    for m in missing:
        lines.append(f"- Nothing in the charter covers this part of the GOAL: \"{m}\". Add a done check or "
                     "constraint quoting it, or put it under out_of_scope if it isn't a requirement.")
    lines += ["", "YOUR DRAFT:", draft.model_dump_json(indent=1)]
    return "\n".join(lines)


def for_worker(c: Charter) -> str:
    """The charter as the worker sees it (never the hidden tests, never the reviewer's prompt)."""
    lines = ["Your job is defined by this charter.", "", "GOAL (the user's words, unchanged):", c.goal, ""]
    if c.clarifications:
        lines += ["CLARIFICATIONS from the user:", *[f"- {x}" for x in c.clarifications], ""]
    lines += ["TRANSFORMATION (what will exist at the end):", c.transformation, "", f"CUSTOMER: {c.customer}", "",
              "DONE CHECKS: each one needs at least one test of its own, in the project's tests, whose test "
              "function name starts with test_<id>_ (for example test_dc1_rounding). An auditor runs these with "
              "pytest. Tests are always part of the job, whatever the goal's language: for non-Python code, a "
              "pytest test may run it (for example `node`) with subprocess. A skipped test counts as failing, "
              "and a test must exercise the real deliverable, never a copy of its logic.",
              *[f"- {d.id}: {d.test_idea}" for d in c.done_checks], ""]
    if c.constraints:
        lines += ["CONSTRAINTS:", *[f"- {x.text}" for x in c.constraints], ""]
    if c.out_of_scope:
        lines += ["OUT OF SCOPE (don't do these):", *[f"- {x}" for x in c.out_of_scope], ""]
    lines += ["YOU MAY DECIDE ALONE:", *[f"- {x}" for x in c.decision_rights.may_decide],
              "YOU MUST NEVER:", *[f"- {x}" for x in c.decision_rights.never], "",
              "When you finish, report honestly: status done only if every done check has a passing test."]
    return "\n".join(lines)
