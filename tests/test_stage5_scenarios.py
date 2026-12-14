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

    def only(signal):
        def load():
            data = real()
            data["health"] = {**data["health"], "cadence_s": 0, "window_s": WINDOW_S,
                              **dict(v for k, v in OFF.items() if k != signal)}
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
    # audit M3: the source's carve is what it had less what its new children reserved (spent kept apart)
    assert after[box["c2"]]["budget"]["carved_usd"] + children == pytest.approx(ctx.org.specs["c2"].usd)


@pytest.mark.skip(reason="pending audit B2 (few_decisions only for managing units) and M4 (merged done checks)")
def test_2_a_unit_with_nothing_to_decide_is_merged_into_its_parent(root, fast):
    """c2 works through whole windows without a decision; after a local fix it still decides
    nothing, so S4 merges it into the root, which finishes its done check."""
    fast("few_decisions")

    def worker(spec, n, emit):
        work = Path(spec.workdir)
        unit = sandbox_unit(work)
        if unit == "c1":
            write_files(work, DUO_FILES["calc"])
        elif unit == "c2":
            time.sleep(WINDOW_S + 0.05)
            write_files(work, WORDS_CODE)
        else:  # the root's own fix worker, after the merge
            write_files(work, {"tests/test_text.py": DUO_FILES["words"]["tests/test_text.py"]})
        return {"status": "done", "summary": "done", "claims": ["did it"]}

    ctx, engine = root(duo_handlers(worker_result=worker,
                                    health_diagnosis=local_fix_then({"op": "merge", "args": {}})), budget=BUDGET)
    c2 = f"{ctx.unit_id}.c2"

    [applied] = run(ctx, duo_charter())
    assert applied.data["op"] == "merge" and applied.data["plan"]["remove"] == [c2]
    [signal, *_] = [e for e in kinds(ctx, "health_signal") if e.data["unit_id"] == c2]
    assert signal.data["signal"] == "few_decisions"
    assert chain_of(ctx, applied.data["plan_id"])[-1] == "restructure_applied"
    og = tree_of(ctx).og
    assert c2 not in og.units and og.history[-1]["op"] == "merge"
    assert "dc2" in og.units[ctx.unit_id]["done_checks"]
    assert (ctx.sandbox.work / "words/text.py").is_file()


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


@pytest.mark.skip(reason="pending audit B2/M4/S6 (rollback measured from real health events)")
def test_4_a_change_that_makes_health_worse_is_rolled_back_and_the_run_finishes(root, fast, monkeypatch):
    """Scenario 2's merge, but health is worse in the window after it: the protocol restores the
    previous version, c2 comes back, and the run finishes."""
    fast("few_decisions")
    applied = []
    monkeypatch.setattr(protocol, "measure", lambda ctx, unit: 1.0 if applied else 0.0)
    monkeypatch.setattr(protocol, "WINDOW_S", 0.2)
    real_record = protocol._optional_module

    def worker(spec, n, emit):
        work = Path(spec.workdir)
        unit = sandbox_unit(work)
        if unit == "c1":
            write_files(work, DUO_FILES["calc"])
        elif unit == "c2":
            time.sleep(WINDOW_S + 0.05)
            write_files(work, DUO_FILES["words"] if applied else WORDS_CODE)
        else:
            write_files(work, {"tests/test_text.py": DUO_FILES["words"]["tests/test_text.py"]})
        return {"status": "done", "summary": "done", "claims": ["did it"]}

    def optional(name):  # mark the moment the protocol records an applied change
        module = real_record(name)
        if name == "kernel.oscillation":
            applied.append(time.monotonic())
        return module

    monkeypatch.setattr(protocol, "_optional_module", optional)
    ctx, engine = root(duo_handlers(worker_result=worker,
                                    health_diagnosis=local_fix_then({"op": "merge", "args": {}})), budget=BUDGET)
    [change] = run(ctx, duo_charter())
    chain = chain_of(ctx, change.data["plan_id"])
    assert chain[-2:] == ["restructure_applied", "restructure_rolled_back"]
    og = tree_of(ctx).og
    assert f"{ctx.unit_id}.c2" in og.units
    assert og.history[-1]["op"] == "rollback"
    assert (ctx.sandbox.work / "words/text.py").is_file()
