"""Stage 5 step 9, offline: whole fake runs where a health signal goes through diagnosis, the
decision rules and the safe change protocol (checkpoint, apply, measure, maybe roll back), and
the run still finishes. Windows are short so a fake run can show a signal, a local fix, a new
attempt and the signal again; the rule each scenario is about keeps its configured threshold."""

import json
import time
from pathlib import Path

import pytest

from kernel import config, protocol
from kernel.charter import Charter
from kernel.functions import table_of
from kernel.tree import tree_of
from kernel.unit import UnitStatus
from kernel.unit_runner import after_charter
from log.events import read_events
from tests.delegate_fakes import act, write_files
from tests.stage3_fakes import DUO_FILES, DUO_SRC, duo_charter, duo_handlers, root  # noqa: F401

pytestmark = pytest.mark.slow

WINDOW_S = 0.3
BUDGET = 6.0

# Scenario 1's `words` child has grown to two modules (slug and count).
COUNT_SRC = "`words/count.py` has count(s) that returns how many words s has"
TEXT = {"words/__init__.py": "", "words/text.py": DUO_FILES["words"]["words/text.py"],
        "tests/test_text.py": DUO_FILES["words"]["tests/test_text.py"]}
COUNT = {"words/count.py": "def count(s):\n    return len(s.split())\n",
         "tests/test_count.py": "from words.count import count\n\n\ndef test_dc3_count():\n"
                                "    assert count('a b c') == 3\n"}
WORDS_CODE = {k: v for k, v in DUO_FILES["words"].items() if not k.startswith("tests/")}


def grown_charter() -> Charter:
    return Charter.model_validate({
        "goal": f"Build two small Python packages. {DUO_SRC['calc']}. {DUO_SRC['words']}. {COUNT_SRC}.",
        "transformation": "two packages calc and words", "customer": "the user", "budget": {},
        "done_checks": [{"id": "dc1", "test_idea": "add returns the sum", "source_trace": DUO_SRC["calc"]},
                        {"id": "dc2", "test_idea": "slug joins words with dashes", "source_trace": DUO_SRC["words"]},
                        {"id": "dc3", "test_idea": "count counts words", "source_trace": COUNT_SRC}],
        "constraints": [], "out_of_scope": [], "decision_rights": {"may_decide": [], "must_ask": []},
        "open_questions": []})


def grown_activities():
    return {"activities": [
        act("A1", "calc", ["dc1"], list(DUO_FILES["calc"]), source=DUO_SRC["calc"]),
        act("A2", "words", ["dc2", "dc3"], [*TEXT, *COUNT], source=f"{DUO_SRC['words']} ... {COUNT_SRC}"),
    ]}


OFF = {"escalation_rising": ("escalation_increase", 99), "repeated_audit_failures": ("audit_failures", 99),
       "heavy_messaging": ("pair_messages", 99), "few_decisions": ("max_quiet_decisions", -1),
       "report_mismatch": ("report_mismatches", 99), "budget_ahead_of_progress": ("budget_progress_gap", 9)}


@pytest.fixture
def fast(monkeypatch):
    """Short health windows and parent polls; only the named signal can fire."""
    real = config.load_engines

    def only(*signals, window=WINDOW_S):
        def load():
            data = real()
            data["health"] = {**data["health"], "cadence_s": 0, "window_s": window,
                              **dict(v for k, v in OFF.items() if k not in signals)}
            data["unfold"] = {**(data.get("unfold") or {}), "poll_s": 0.05}
            return data
        monkeypatch.setattr(config, "load_engines", load)
    return only


def sandbox_unit(work: Path) -> str | None:
    """The child id a worker call runs for: its sandbox is .../children/<cid>-<attempt>-<id>/..."""
    parts = work.parts
    found = [parts[i + 1] for i in range(len(parts) - 1) if parts[i] == "children"]
    return found[-1].rsplit("-", 2)[0] if found else None


def wait_for(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def kinds(ctx, *types):
    return [e for e in read_events(ctx.log.path) if e.type in types]


def diagnosed(ctx, uid, n):
    return len([e for e in kinds(ctx, "diagnosis") if e.data.get("unit_id") == uid]) >= n


def total(ledger):
    return ledger.spent_usd + ledger.held_usd() + ledger.left_usd()


def local_fix_then(operation):
    """S4: a local fix first; the structural operation once the signal persisted after it."""
    def diagnose(spec, n, emit):
        data = json.loads(spec.prompt)
        if not data["persistent_signals"] or not data["unit_id"].endswith(".c2"):
            return {"kind": "non_structural", "reason": "Try a local fix first.",
                    "fix": {"kind": "re_prompt", "note": "Say what you decided and why."}}
        return {"kind": "structural", "reason": "The signal persisted after a local fix.", "operation": operation}
    return diagnose


def chain_of(ctx, plan_id):
    return [e.type for e in kinds(ctx, "restructure_proposed", "restructure_checked", "restructure_applied",
                                  "restructure_rolled_back") if e.data.get("plan_id") == plan_id]


def run(ctx, charter):
    ctx.options.update(mode="unfold", goal=charter.goal)
    status, detail, *_ = after_charter(ctx, charter)
    assert status == UnitStatus.done, detail
    assert total(ctx.ledger) == pytest.approx(BUDGET)
    return kinds(ctx, "restructure_applied")


def test_1_a_task_that_grows_is_split_and_the_run_finishes(root, fast):
    """The words child carries two modules; it spends ahead of progress, a local fix doesn't help,
    S4 calls it structural, the split is applied at a checkpoint, and the new children finish it."""
    fast("budget_ahead_of_progress")
    box = {}

    def worker(spec, n, emit):
        work = Path(spec.workdir)
        unit = sandbox_unit(work)
        if unit == "c1":
            write_files(work, DUO_FILES["calc"])
        elif unit == "c2":
            write_files(work, TEXT)  # count never gets done in this slice
            rounds = box.setdefault("rounds", 0)
            box["rounds"] += 1
            if rounds < 2:
                time.sleep(WINDOW_S + 0.05)
                # The parent's commitment sample as real spending would give it (a fake call costs little).
                box["ctx"].log.ours("commitment_sample", "80% spent, 0/2 done", unit_id=box["c2"],
                                    spend=0.8, done=0, total=2, progress=0.0)
                assert wait_for(lambda: diagnosed(box["ctx"], box["c2"], rounds + 1))
            return {"status": "done", "summary": "slug only; count is still missing", "claims": ["slug"]}
        elif unit == "count":
            write_files(work, COUNT)
        elif unit == "text":
            write_files(work, TEXT)
        return {"status": "done", "summary": "done", "claims": ["did it"]}

    groups = [{"cid": "text", "title": "slug", "owns": list(TEXT), "done_checks": ["dc2"]},
              {"cid": "count", "title": "count", "owns": list(COUNT), "done_checks": ["dc3"]}]
    ctx, engine = root(duo_handlers(
        activities=lambda spec, n, emit: grown_activities(),
        child_wording=lambda spec, n, emit: {"children": [
            {"cid": "c1", "transformation": "calc/ops.py with add", "customer": "the user"},
            {"cid": "c2", "transformation": "words with slug and count", "customer": "the user"}]},
        worker_result=worker,
        health_diagnosis=local_fix_then({"op": "split", "args": {"groups": groups}})), budget=BUDGET)
    box.update(ctx=ctx, c2=f"{ctx.unit_id}.c2")

    [applied] = run(ctx, grown_charter())
    assert applied.data["op"] == "split"
    chain = chain_of(ctx, applied.data["plan_id"])
    assert chain[0] == "restructure_proposed" and chain[-1] == "restructure_applied"
    assert not kinds(ctx, "restructure_rolled_back")
    og = tree_of(ctx).og
    assert {f"{box['c2']}.text", f"{box['c2']}.count"} <= set(og.units)
    assert og.history[-1]["op"] == "split"
    assert (ctx.sandbox.work / "words/count.py").is_file()
    i = next(i for i, h in enumerate(og.history) if h["op"] == "split")
    after = og.history[i]["snapshot"]["units_by_id"]
    children = sum(u["budget"]["carved_usd"] for u in after.values() if u["parent"] == box["c2"])
    # audit M3: the source's carve is what it had less what its new children reserved (spent kept apart).
    # Money the parent moved to c2 after the split (a slow machine's later top-up) wasn't there at the split.
    events = read_events(ctx.log.path)
    at = next(k for k, e in enumerate(events) if e.type == "restructure_applied"
              and e.data.get("plan_id") == applied.data["plan_id"])
    later = sum(e.data.get("usd") or 0.0 for e in events[at + 1:]
                if e.type == "budget_moved" and e.data.get("unit_id") == box["c2"])
    assert after[box["c2"]]["budget"]["carved_usd"] + children == pytest.approx(ctx.org.specs["c2"].usd - later)


PKG = {"words/__init__.py": "from words.text import slug\nfrom words.count import count\n",
       "tests/test_words_pkg.py": "import words\n\n\ndef test_pkg():\n    assert words.count(words.slug('a b')) == 1\n"}
TASK_FILES = {"T1": {k: v for k, v in TEXT.items() if k != "words/__init__.py"}, "T2": COUNT, "T3": PKG}


def words_plan():
    from tests.delegate_fakes import task
    return {"tasks": [task("T1", "slug", list(TASK_FILES["T1"]), "tests/test_text.py", ["dc2"]),
                      task("T2", "count", list(COUNT), "tests/test_count.py", ["dc3"]),
                      task("T3", "package", list(PKG), "tests/test_words_pkg.py", [], deps=["T1", "T2"])],
            "interfaces": [], "layout": "words/ holds slug and count; one test file each"}


def test_2_a_manager_with_nothing_to_decide_is_merged_into_its_parent(root, fast):
    """The words child delegates three small tasks and then decides nothing through whole windows of
    work. After a local fix it still decides nothing, so S4 merges it into the root; the root's own
    worker finishes its done checks (audit M4) and the run completes."""
    from tests.delegate_fakes import task_of
    window = 2.5  # the quiet span is two windows; T3 starts inside it, so the signal waits for its result
    fast("few_decisions", window=window)
    box = {}

    def task_worker(spec, n, emit):
        tid = task_of(spec.prompt)
        if tid == "T2":  # the second task finishes once the first signal had its local fix
            assert wait_for(lambda: diagnosed(box["ctx"], box["c2"], 1))
        elif tid == "T1":
            time.sleep(2 * window + 0.1)
        else:  # T3 ends after the quiet span since the first signal
            first = next(e for e in kinds(box["ctx"], "health_signal") if e.data["unit_id"] == box["c2"])
            time.sleep(max(0.0, first.data["window"]["end"] + 2 * window + 0.1 - time.time()))
        write_files(Path(spec.workdir), TASK_FILES[tid])
        return {"status": "done", "summary": f"{tid} done", "extra_reads": [], "failure_cause": None}

    def worker(spec, n, emit):
        work = Path(spec.workdir)
        if sandbox_unit(work) == "c1":
            write_files(work, DUO_FILES["calc"])
        else:  # the root's own worker, finishing what the merged unit left
            write_files(work, {**TEXT, **COUNT, **PKG})
        return {"status": "done", "summary": "done", "claims": ["did it"]}

    acts = grown_activities()
    acts["activities"][1]["touches"] = acts["activities"][1]["outputs"] = [*TEXT, *COUNT, *PKG]
    ctx, engine = root(duo_handlers(
        activities=lambda spec, n, emit: acts,
        child_wording=lambda spec, n, emit: {"children": [
            {"cid": "c1", "transformation": "calc/ops.py with add", "customer": "the user"},
            {"cid": "c2", "transformation": "words with slug and count", "customer": "the user"}]},
        plan=lambda spec, n, emit: words_plan(), task_result=task_worker, worker_result=worker,
        health_diagnosis=local_fix_then({"op": "merge", "args": {}})), budget=BUDGET)
    ctx.task.limits.delegate_min_checks = 2  # the fake charters are tiny
    ctx.ledger.budget_turns = 240  # three task workers in a child need more turns than the 80 default
    box.update(ctx=ctx, c2=f"{ctx.unit_id}.c2")
    c2 = box["c2"]

    [applied] = run(ctx, grown_charter())
    assert applied.data["op"] == "merge" and applied.data["plan"]["remove"] == [c2]
    signals = [e.data["signal"] for e in kinds(ctx, "health_signal") if e.data["unit_id"] == c2]
    assert signals and set(signals) == {"few_decisions"}
    assert not any(e.data["signal"] == "few_decisions" and e.data["unit_id"] != c2 for e in kinds(ctx, "health_signal"))
    assert chain_of(ctx, applied.data["plan_id"])[-1] == "restructure_applied"
    og = tree_of(ctx).og
    assert c2 not in og.units and og.history[-1]["op"] == "merge"
    assert {"dc2", "dc3"} <= set(og.units[ctx.unit_id]["done_checks"])
    assert all((ctx.sandbox.work / p).is_file() for p in [*TEXT, *COUNT])


def test_3_an_untrusted_unit_has_its_rights_narrowed(root, fast):
    """c2's reports keep disagreeing with what the parent sees; after a local fix they still do,
    so S4 narrows its interface rights. The kernel reads the new right and the run finishes."""
    fast("report_mismatch")
    box = {}

    def worker(spec, n, emit):
        work = Path(spec.workdir)
        unit = sandbox_unit(work)
        if unit == "c1":
            write_files(work, DUO_FILES["calc"])
        elif unit == "c2":
            rounds = box.setdefault("rounds", 0)
            box["rounds"] += 1
            if rounds < 2:
                write_files(work, WORDS_CODE)
                time.sleep(WINDOW_S + 0.05)
                for _ in range(2):  # the parent's spot-check findings (threshold: 2 per window)
                    box["ctx"].log.ours("report_mismatch", f"{box['c2']} reported done; no test", kind="spot_check",
                                        claimed="done", actual="its done check has no test", unit_id=box["c2"])
                assert wait_for(lambda: diagnosed(box["ctx"], box["c2"], rounds + 1))
                return {"status": "done", "summary": "slug done and tested", "claims": ["tested"]}
            write_files(work, DUO_FILES["words"])
        return {"status": "done", "summary": "done", "claims": ["did it"]}

    ctx, engine = root(duo_handlers(worker_result=worker, health_diagnosis=local_fix_then(
        {"op": "adjust_rights", "args": {"function": "interface_changes", "level": "never"}})), budget=BUDGET)
    box.update(ctx=ctx, c2=f"{ctx.unit_id}.c2")

    [applied] = run(ctx, duo_charter())
    assert applied.data["op"] == "adjust_rights"
    assert applied.data["plan"]["rights"]["to"] == "never"
    assert table_of(ctx).right(box["c2"], "interface_changes") == "never"
    assert tree_of(ctx).og.history[-1]["op"] == "adjust_rights"


def test_4_a_split_that_makes_health_worse_is_rolled_back_and_the_run_finishes(root, fast):
    """Scenario 1's split, but both new children keep failing their audits: health is worse in the
    window after the change than before it (measured from real health signals, no stubbed score),
    so the protocol restores the previous version; the words child gets its slice back and finishes."""
    window = 6.0  # the measurement window must cover two audits of the new children
    fast("budget_ahead_of_progress", "repeated_audit_failures", window=window)
    box = {"rolled": False}

    def rolled_back():
        return bool(kinds(box["ctx"], "restructure_rolled_back"))

    def worker(spec, n, emit):
        work = Path(spec.workdir)
        unit = sandbox_unit(work)
        if unit == "c1":
            write_files(work, DUO_FILES["calc"])
        elif unit == "c2":
            if rolled_back():  # its slice is back: it finishes both modules
                write_files(work, {**TEXT, **COUNT})
                return {"status": "done", "summary": "slug and count", "claims": ["both"]}
            write_files(work, TEXT)
            rounds = box.setdefault("rounds", 0)
            box["rounds"] += 1
            if rounds < 2:
                time.sleep(window + 0.05)
                box["ctx"].log.ours("commitment_sample", "80% spent, 0/2 done", unit_id=box["c2"],
                                    spend=0.8, done=0, total=2, progress=0.0)
                assert wait_for(lambda: diagnosed(box["ctx"], box["c2"], rounds + 1))
            return {"status": "done", "summary": "slug only; count is still missing", "claims": ["slug"]}
        elif unit in ("text", "count"):  # the new children keep failing: a wrong slug, count untested
            if unit == "text":
                write_files(work, {"words/text.py": "def slug(s):\n    return s\n"})
            else:
                write_files(work, {k: v for k, v in COUNT.items() if not k.startswith("tests/")})
            child = f"{box['c2']}.{unit}"
            if not box.get(child):  # the parent's spot checks fail twice in the first round, so the
                box[child] = True   # signal does not depend on how far apart slow rework rounds land
                for _ in range(2):
                    box["ctx"].log.ours("spot_check", f"{child}: wrong output", unit_id=child, passed=False)
        return {"status": "done", "summary": "done", "claims": ["did it"]}

    groups = [{"cid": "text", "title": "slug", "owns": list(TEXT), "done_checks": ["dc2"]},
              {"cid": "count", "title": "count", "owns": list(COUNT), "done_checks": ["dc3"]}]
    ctx, engine = root(duo_handlers(
        activities=lambda spec, n, emit: grown_activities(),
        child_wording=lambda spec, n, emit: {"children": [
            {"cid": "c1", "transformation": "calc/ops.py with add", "customer": "the user"},
            {"cid": "c2", "transformation": "words with slug and count", "customer": "the user"}]},
        worker_result=worker,
        health_diagnosis=local_fix_then({"op": "split", "args": {"groups": groups}})), budget=BUDGET)
    box.update(ctx=ctx, c2=f"{ctx.unit_id}.c2")

    [change] = run(ctx, grown_charter())
    chain = chain_of(ctx, change.data["plan_id"])
    assert chain[-2:] == ["restructure_applied", "restructure_rolled_back"]
    [rolled] = kinds(ctx, "restructure_rolled_back")
    assert rolled.data["score"] > rolled.data["previous"]
    assert any(e.data["signal"] == "repeated_audit_failures" and e.data["unit_id"].startswith(f"{box['c2']}.")
               for e in kinds(ctx, "health_signal"))
    og = tree_of(ctx).og
    assert og.history[-1]["op"] == "rollback"
    assert not og.children(box["c2"])
    assert (ctx.sandbox.work / "words/count.py").is_file()
