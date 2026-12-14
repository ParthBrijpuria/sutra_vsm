"""Stage 4 fakes: `trio`, a goal with a second level. The root's areas are `calc/` and `words/`;
inside `calc/` there are two independent parts, `calc/add/` and `calc/mul/`, each with its own
test. The root unfolds by top folder; the calc child, looking at its own slice, can unfold again."""

from __future__ import annotations

import re
from pathlib import Path

from kernel.charter import Charter
from tests.delegate_fakes import act, default_handlers, write_files

TRI_GOAL = ("Build small Python packages. `calc/add/ops.py` has add(a, b) that returns the sum. "
            "`calc/mul/ops.py` has mul(a, b) that returns the product. "
            "`words/text.py` has slug(s) that lowercases and joins words with dashes.")
TRI_SRC = {"add": "`calc/add/ops.py` has add(a, b) that returns the sum",
           "mul": "`calc/mul/ops.py` has mul(a, b) that returns the product",
           "words": "`words/text.py` has slug(s) that lowercases and joins words with dashes"}
TRI_FILES = {
    "add": {"calc/add/__init__.py": "", "calc/add/ops.py": "def add(a, b):\n    return a + b\n",
            "tests/test_add.py": "from calc.add.ops import add\n\n\ndef test_dc1_add():\n    assert add(2, 3) == 5\n"},
    "mul": {"calc/mul/__init__.py": "", "calc/mul/ops.py": "def mul(a, b):\n    return a * b\n",
            "tests/test_mul.py": "from calc.mul.ops import mul\n\n\ndef test_dc2_mul():\n    assert mul(2, 3) == 6\n"},
    "words": {"words/__init__.py": "", "words/text.py": "def slug(s):\n    return '-'.join(s.lower().split())\n",
              "tests/test_text.py": "from words.text import slug\n\n\ndef test_dc3_slug():\n"
                                    "    assert slug('Hello Big World') == 'hello-big-world'\n"},
}
DC = {"add": "dc1", "mul": "dc2", "words": "dc3"}


def tri_charter() -> Charter:
    return Charter.model_validate({
        "goal": TRI_GOAL, "transformation": "packages calc.add, calc.mul and words", "customer": "the user",
        "budget": {}, "constraints": [], "out_of_scope": [], "open_questions": [],
        "decision_rights": {"may_decide": [], "must_ask": []},
        "done_checks": [{"id": DC[p], "test_idea": f"{p} works", "source_trace": TRI_SRC[p]} for p in DC]})


def _act(aid, part, deps=()):
    return act(aid, part, [DC[part]], list(TRI_FILES[part]), deps=deps, source=TRI_SRC[part], uncertainty="high")


def tri_activities(spec, n, emit) -> dict:
    """The root sees three activities; a child sees only the work in its own slice."""
    p = spec.prompt
    if "YOUR SLICE" in p:
        slice_ = p.split("YOUR SLICE", 1)[1].split("\n\n", 1)[0]
        parts = [x for x in ("add", "mul", "words") if any(f in slice_ for f in TRI_FILES[x] if f.endswith(".py")
                                                          and not f.endswith("__init__.py"))]
        return {"activities": [_act(f"A{i + 1}", x) for i, x in enumerate(parts)]}
    return {"activities": [_act("A1", "add"), _act("A2", "mul"), _act("A3", "words")]}


def tri_labels(spec, n, emit) -> dict:
    ids = re.findall(r"^- (A\d+) ", spec.prompt, re.M)
    return {"labels": [{"id": a, "technology": "python", "customer": "developer", "time": "one-off",
                        "decision_load": "med"} for a in ids]}


def tri_part(prompt: str) -> str | None:
    for line in prompt.splitlines():
        if "YOUR PART" in line:
            found = [x for x in ("add", "mul", "words") if TRI_SRC[x][:20] in line]
            return found[0] if len(found) == 1 else None
    return None


def tri_worker(files=None):
    files = files or TRI_FILES

    def handler(spec, n, emit):
        line = next((l for l in spec.prompt.splitlines() if "YOUR PART" in l), "")
        parts = [x for x in ("add", "mul", "words") if TRI_SRC[x][:20] in line]
        for x in parts:
            write_files(Path(spec.workdir), files[x])
        return {"status": "done", "summary": f"{', '.join(parts)} done", "claims": ["did it"]}
    return handler


def tri_wording(spec, n, emit) -> dict:
    cids = re.findall(r"^- (c\d+): ", spec.prompt, re.M)
    return {"children": [{"cid": c, "transformation": f"part {c}", "customer": "the user"} for c in cids]}


def tri_handlers(**over) -> dict:
    h = default_handlers(
        activities=tri_activities, driver_labels=tri_labels, child_wording=tri_wording,
        registry=lambda spec, n, emit: {"interfaces": []},
        renegotiation=lambda spec, n, emit: {"action": "none", "reason": "fine"},
        worker_result=tri_worker())
    h.update(over)
    return h


def deep_config(monkeypatch, **over):
    """Test calibration: a small fake job counts as overloaded, so auto may unfold at every level.
    The rules themselves are the real ones; only the load threshold is lowered for the fake."""
    from kernel import mode
    real = mode.unfold_config()
    cfg = {**real, "breaking_decisions": 1, "breaking_context": 1000, **over}
    monkeypatch.setattr(mode, "unfold_config", lambda: dict(cfg))
    return cfg
