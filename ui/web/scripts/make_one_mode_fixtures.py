"""One mode (part B1): build the VSM tab's fixtures. Run from the repository root:

    python ui/web/scripts/make_one_mode_fixtures.py [path/to/62fd9a8d-....events.jsonl]

Writes, under ui/web/src/fixtures/v2/:

  goal_handout_62fd9a8d.json
      The real run 62fd9a8d (`create me a google calendar clone`: hand out 5 tasks, an alarm, an
      integration round), shaped like GET /api/runs/<id> (header, events, unit fold). Only kernel
      events are kept (agent tokens are dropped after folding). Local paths, names and emails are
      replaced.

  contract-sample/contract_sample_830da318.json
      A CONTRACT SAMPLE, not a recording: the real 830da318 kernel events with `unit_choice` /
      `unit_choice_checked` events inserted per docs/one_mode_plan.md: a refusal and a re-choice at
      the root, a work_myself / hand_out choice in each child, a mid-work divide by task T3 of c2
      (promoted into the unit u-830da318.c2.t3), and an alarm a child raises that the root resolves.
      The real fake-engine recording and the live calendar run replace it later.
"""
import copy
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from log.events import Event, read_events  # noqa: E402
from log.units import fold_unit  # noqa: E402
from viewer.show import is_meaningful  # noqa: E402

OUT = Path("ui/web/src/fixtures/v2")
LOG_62 = Path("var/logs/62fd9a8d-53ca-4c53-a18c-33032b55b31a.events.jsonl")

HOME = re.compile(r"[A-Za-z]:(?:\\\\|\\|/)+Users(?:\\\\|\\|/)+[^\\/\"'\s]+", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
NAMES = re.compile(r"\b(Parth|Brijpuria)\b", re.I)


def clean(v):
    """Strip local home paths, names and emails from every string."""
    if isinstance(v, str):
        v = HOME.sub("C:/home/dev", v)
        v = EMAIL.sub("<email>", v)
        return NAMES.sub("dev", v)
    if isinstance(v, list):
        return [clean(x) for x in v]
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    return v


def detail(run_id: str, events: list[Event], header_extra: dict | None = None) -> dict:
    """GET /api/runs/<id>, kernel events only."""
    start = next((e for e in events if e.type == "run_started"), None)
    header = dict(start.data.get("header", {})) if start else {}
    header.update(header_extra or {})
    unit = fold_unit(events)
    kept = [e for e in events if e.src == "ours"]
    return clean({
        "run_id": run_id,
        "header": header,
        "events": [{**e.model_dump(), "meaningful": is_meaningful(e) or e.type.startswith("unit_choice")} for e in kept],
        "closed": any(e.type == "run_closed" for e in events),
        "has_diff": False,
        "has_tests": False,
        "unit": unit,
    })


def write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"Users[\\/]+(?!dev)", text.replace("C:/home/dev", "")), f"a local path is left in {path}"
    print(f"wrote {path} ({len(payload['events'])} events, {len(text) // 1024} KiB)")


# --- 62fd9a8d -------------------------------------------------------------------------------

def make_62(log: Path) -> None:
    events = read_events(log)
    write(OUT / "goal_handout_62fd9a8d.json", detail(events[0].run_id, events))


# --- the contract sample ----------------------------------------------------------------------

def make_contract_sample() -> None:
    src = json.loads((OUT / "stage4_unfold_830da318.json").read_text(encoding="utf-8"))
    run_id = "c0471ac7-5a3e-4e11-830d-a318c0471ac7"
    base = [Event.model_validate({k: v for k, v in e.items() if k != "meaningful"}) for e in src["events"] if e["src"] == "ours"]
    root, c1, c2, c3 = "u-830da318", "u-830da318.c1", "u-830da318.c2", "u-830da318.c3"
    t3 = c2 + ".t3"

    def ev(like: Event, type_: str, summary: str, data: dict, unit: str | None = None, parent: str | None = None,
           task: str | None = None) -> Event:
        e = Event(seq=0, run_id=like.run_id, engine=like.engine, src="ours", type=type_, time=like.time,
                  unit_id=unit or like.unit_id, parent_unit_id=parent if parent is not None else like.parent_unit_id,
                  task_id=task, summary=summary, data=data)
        return e

    def find(pred) -> int:
        return next(i for i, e in enumerate(base) if pred(e))

    inserts: dict[int, list[Event]] = {}

    def after(i: int, *new: Event) -> None:
        inserts.setdefault(i, []).extend(new)

    # Root: divide into 4 parts by activity is refused (two parts would own the same file), then 3 by area.
    i = find(lambda e: e.type == "work_mode_chosen" and e.unit_id == root)
    unfold = next(e for e in base if e.type == "unfold_decision" and e.unit_id == root)
    wm = base[i]
    cands = [{k: c.get(k) for k in ("kind", "name", "net", "passed", "rules")} for c in unfold.data["candidates"]]
    evidence = {"inputs": wm.data.get("inputs", {}), "candidates": cands}
    hard_ok = [{"rule": "max depth", "passed": True, "detail": "depth 1 of 3", "hard": True},
               {"rule": "units left", "passed": True, "detail": "4 of 12 made, 1 of 8 live", "hard": True}]
    after(i,
          ev(wm, "unit_choice", "divide · 4 parts · start",
             {"s": "S3", "unit_id": root, "tool": "divide", "when": "start", "attempt": 1, "by": root, "forced": False,
              "reason": "four activity groups can be built and tested apart",
              "parts": [{"title": "ledger", "owns": ["ledger/", "tests/test_ledger.py"]},
                        {"title": "bank importer", "owns": ["importers/__init__.py", "importers/bank/"]},
                        {"title": "receipts importer", "owns": ["importers/__init__.py", "importers/receipts/"]},
                        {"title": "reports", "owns": ["reports/", "tests/test_reports.py"]}],
              "evidence": evidence}),
          ev(wm, "unit_choice_checked", "divide refused: two parts own importers/__init__.py",
             {"s": "S5", "unit_id": root, "tool": "divide", "accepted": False, "attempt": 1,
              "rules": hard_ok + [
                  {"rule": "disjoint ownership", "passed": False,
                   "detail": "bank importer and receipts importer both own importers/__init__.py", "hard": True},
                  {"rule": "min budget per child", "passed": True, "detail": "$2.98 each ≥ $0.40", "hard": True},
                  {"rule": "coupling", "passed": True, "detail": "0.12 < 0.34 (advice)", "hard": False}],
              "refused": "bank importer and receipts importer both own importers/__init__.py", "next": "re_choose"}),
          ev(wm, "unit_choice", "divide · 3 parts · start (attempt 2)",
             {"s": "S3", "unit_id": root, "tool": "divide", "when": "start", "attempt": 2, "by": root, "forced": False,
              "reason": "its three packages barely share files",
              "parts": [{"title": "ledger", "owns": ["ledger/", "tests/test_ledger.py", "tests/c1/"]},
                        {"title": "importers", "owns": ["importers/", "tests/test_bank.py", "tests/test_receipts.py"]},
                        {"title": "reports", "owns": ["reports/", "tests/test_reports.py", "tests/c3/"]}],
              "evidence": evidence}),
          ev(wm, "unit_choice_checked", "divide accepted",
             {"s": "S5", "unit_id": root, "tool": "divide", "accepted": True, "attempt": 2,
              "rules": hard_ok + [
                  {"rule": "disjoint ownership", "passed": True, "detail": "3 parts, no file owned twice", "hard": True},
                  {"rule": "min budget per child", "passed": True, "detail": "$2.96 each ≥ $0.40", "hard": True},
                  {"rule": "each child smaller", "passed": True, "detail": "26, 26 and 3 of 60 done checks", "hard": True},
                  {"rule": "breaking point", "passed": True, "detail": "8 projected decisions < 14 (advice)", "hard": False}],
              "refused": None, "next": "proceed"}))

    # Each child's start choice, right after its own legacy decision.
    def child_choice(unit: str, tool: str, reason: str, **extra) -> None:
        j = find(lambda e: e.type == "work_mode_chosen" and e.unit_id == unit)
        like = base[j]
        after(j,
              ev(like, "unit_choice", f"{tool} · start", {"s": "S3", "unit_id": unit, "tool": tool, "when": "start", "attempt": 1,
                                                       "by": unit, "forced": False, "reason": reason, **extra, "evidence": {}}),
              ev(like, "unit_choice_checked", f"{tool} accepted",
                 {"s": "S5", "unit_id": unit, "tool": tool, "accepted": True, "attempt": 1, "refused": None, "next": "proceed",
                  "rules": [{"rule": "max depth", "passed": True, "detail": "depth 1 of 3", "hard": True}] + (
                      [{"rule": "plan", "passed": True, "detail": "a valid plan with ≥ 2 tasks", "hard": True}] if tool == "hand_out" else [])}))

    child_choice(c3, "work_myself", "it is a small job (3 done checks)")
    child_choice(c1, "hand_out", "its five steps share one package but can be built in order by separate workers", tasks=5)
    child_choice(c2, "hand_out", "the bank and receipts tools can be built side by side", tasks=3)

    # c1 asks for help (algedonic) after its first task; the root resolves it later.
    j = find(lambda e: e.type == "task_finished" and e.unit_id == c1)
    like = base[j]
    alarm_id = "0c1a1a2m-c1-help"
    after(j,
          ev(like, "unit_choice", "raise_alarm · mid_work",
             {"s": "S3", "unit_id": c1, "tool": "raise_alarm", "when": "mid_work", "attempt": 1, "by": "T2", "forced": False,
              "reason": "T2 can't tell whether recurring postings count toward a month's budget",
              "alarm": {"type": "help", "text": "Do recurring postings count toward the month's budget?"}, "evidence": {}}, task="T2"),
          ev(like, "unit_choice_checked", "raise_alarm accepted",
             {"s": "S5", "unit_id": c1, "tool": "raise_alarm", "accepted": True, "attempt": 1, "refused": None, "next": "proceed",
              "rules": [{"rule": "alarm handling", "passed": True, "detail": "c1 may raise alarms to its parent", "hard": True}]}),
          ev(like, "alarm_raised", "help: Do recurring postings count toward the month's budget?",
             {"alarm_id": alarm_id, "type": "help", "unit_id": c1, "source": "agent",
              "text": "Do recurring postings count toward the month's budget?", "suppressed": False}),
          ev(like, "alarm_routed", f"help routed to {root}",
             {"alarm_id": alarm_id, "to_unit": root, "level": 0, "rule": "alarm_handling"}))
    k = find(lambda e: e.type == "task_finished" and e.unit_id == c1 and e.seq > like.seq + 200)
    after(k, ev(base[k], "alarm_resolved", f"{root}: answered from the charter",
                {"alarm_id": alarm_id, "by": root, "action": "answered from the charter: yes, posted recurrings count"},
                unit=root, parent=None))

    # Mid-work divide by task T3 of c2: T3 becomes the unit c2.t3 (promote), works itself, reports back.
    j = find(lambda e: e.type == "task_started" and e.unit_id == c2 and e.task_id == "T3")
    like = base[j]
    t3_owns = ["importers/receipts/__init__.py", "importers/receipts/parser.py", "importers/receipts/__main__.py",
               "tests/c2/test_c2_receipts.py"]
    plan = {"op": "promote", "unit": c2, "reason": "T3 is two jobs: the parser and the CLI", "moves": [],
            "add": [{"unit_id": t3, "parent": c2, "depth": 2, "title": "Receipts package", "owns": t3_owns,
                     "task_id": "T3", "budget_usd": 0.62}], "remove": [], "affected": [c2], "id": "pr0m0te0t3"}
    after(j,
          ev(like, "unit_choice", "divide · mid_work · by T3",
             {"s": "S3", "unit_id": c2, "tool": "divide", "when": "mid_work", "attempt": 1, "by": "T3", "forced": False,
              "reason": "the receipt grammar and the CLI are two jobs with their own done checks",
              "parts": [{"title": "receipt parser"}, {"title": "receipts CLI"}], "evidence": {}}, task="T3"),
          ev(like, "unit_choice_checked", "divide accepted (promote T3)",
             {"s": "S5", "unit_id": c2, "tool": "divide", "accepted": True, "attempt": 1, "refused": None, "next": "proceed",
              "rules": [{"rule": "max depth", "passed": True, "detail": "depth 2 of 3", "hard": True},
                        {"rule": "min budget per child", "passed": True, "detail": "$0.62 ≥ $0.40", "hard": True}]}, task="T3"),
          ev(like, "restructure_proposed", "promote: T3 is two jobs", {"unit_id": c2, "plan_id": "pr0m0te0t3", "op": "promote",
                                                                      "reason": plan["reason"], "plan": plan}),
          ev(like, "restructure_checked", "promote: apply", {"unit_id": c2, "op": "promote", "plan_id": "pr0m0te0t3", "ok": True,
                                                            "decision": "apply", "by": c2, "rule": "creating_children",
                                                            "detail": "c2 may create children"}),
          ev(like, "restructure_applied", "promote: T3 is two jobs", {"unit_id": c2, "op": "promote", "plan_id": "pr0m0te0t3",
                                                                     "reason": plan["reason"], "approved_by": c2, "plan": plan}),
          ev(like, "budget_carved", f"{t3}: $0.62", {"unit_id": t3, "usd": 0.62, "turns": 24, "attempt": 1}),
          ev(like, "unit_created", f"{t3} · Receipts package", {"unit_id": t3, "parent_unit_id": c2, "depth": 2,
                                                                "path": [root, c2, t3], "title": "Receipts package",
                                                                "owns": t3_owns, "task_id": "T3", "attempt": 1}),
          ev(like, "unit_started", f"{t3} · child of {c2} · $0.62", {"unit_id": t3, "parent_unit_id": c2, "depth": 2,
                                                                      "goal": "Receipts package: parse_receipt and the receipts CLI",
                                                                      "owns": t3_owns,
                                                                      "budget": {"budget_usd": 0.62, "budget_turns": 24}},
             unit=t3, parent=c2),
          ev(like, "unit_choice", "work_myself · start", {"s": "S3", "unit_id": t3, "tool": "work_myself", "when": "start",
                                                          "attempt": 1, "by": t3, "forced": False,
                                                          "reason": "it is a small job (8 done checks)", "evidence": {}},
             unit=t3, parent=c2),
          ev(like, "unit_choice_checked", "work_myself accepted", {"s": "S5", "unit_id": t3, "tool": "work_myself", "accepted": True,
                                                                   "attempt": 1, "refused": None, "next": "proceed", "rules": []},
             unit=t3, parent=c2))
    k = find(lambda e: e.type == "task_finished" and e.unit_id == c2 and e.task_id == "T3")
    like = base[k]
    after(k - 1,
          ev(like, "worker_result", "claims done: receipts package", {"round": 0, "status": "done",
                                                                       "summary": "parse_receipt + CLI with tests"},
             unit=t3, parent=c2),
          ev(like, "audit_verdict", "PASS · round 0", {"passed": True, "round": 0, "reasons": [], "review_skipped": None},
             unit=t3, parent=c2),
          ev(like, "unit_report", "done · $0.21 of $0.62", {"report": {"unit_id": t3, "status": "done"}}, unit=t3, parent=c2),
          ev(like, "unit_finished", "done", {"status": "done", "detail": None}, unit=t3, parent=c2),
          ev(like, "budget_returned", f"{t3}: spent $0.21", {"unit_id": t3, "carved": 0.62, "spent": 0.21, "returned": 0.41},
             unit=c2),
          ev(like, "child_report", f"{t3}: done · $0.21", {"unit_id": t3, "status": "done", "over_usd": 0.0}, unit=c2))

    out: list[Event] = []
    for idx, e in enumerate(base):
        out.append(e)
        out.extend(inserts.get(idx, []))
    for n, e in enumerate(out):
        e.seq = n
        e.run_id = run_id
    payload = detail(run_id, out, {
        "run_id": run_id, "title": "CONTRACT SAMPLE: 830da318 + unit_choice events", "task": "contract-sample",
        "contract_sample": True,
        "note": "Not a recording. Real 830da318 kernel events with unit_choice / unit_choice_checked inserted per "
                "docs/one_mode_plan.md (refusal + re-choice, a mid-work divide by a task, an alarm raised and resolved).",
    })
    write(OUT / "contract-sample" / "contract_sample_830da318.json", payload)


# --- the live one-mode calendar run, and a fake-engine recording of a mid-work divide ----------

LOG_LIVE = Path("var/logs/4c54ba5d-9f11-4c75-bce6-bf1705913d5a.events.jsonl")


def make_live(log: Path = LOG_LIVE) -> None:
    """The one live one-mode run (62fd9a8d's goal, $2): the root chose work_myself."""
    events = read_events(log)
    write(OUT / "one_mode_calendar_4c54ba5d.json", detail(events[0].run_id, events))


def make_fake_promote(log: Path) -> None:
    """A FAKE-ENGINE RECORDING (tests/test_mid_work_divide.py::test_a_task_divides_mid_work_and_becomes_a_child_unit,
    run with --basetemp): a hand_out unit whose task T1 calls divide mid-work and becomes a child unit through
    the protocol (op promote). Real kernel events; the agents are the fake engine."""
    events = read_events(log)
    write(OUT / "fake_promote_midwork.json", detail(events[0].run_id, events, {
        "title": "FAKE ENGINE: a task divides mid-work and becomes a unit", "fake_engine": True}))


if __name__ == "__main__":
    import glob
    if LOG_LIVE.exists():
        make_live()
    fake = sorted(glob.glob(str(Path(sys.argv[2]) / "**" / "*.events.jsonl"), recursive=True)) if len(sys.argv) > 2 else []
    if fake:
        make_fake_promote(Path(fake[-1]))
    log = Path(sys.argv[1]) if len(sys.argv) > 1 else LOG_62
    if log.exists():
        make_62(log)
    else:
        print(f"skipped 62fd9a8d: {log} not found (var/ is not in git)")
    make_contract_sample()
