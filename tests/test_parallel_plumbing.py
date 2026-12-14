"""Stage 2, step 0: the plumbing is safe for parallel calls. Offline: a fake engine, 3 workers
on threads, no quota used.

Checked here: the budget ledger (reserve/settle, never over-committed), one event-log writer
(gap-free seq, no torn or mixed lines, per-call turns and tags, a raw log per call), one SQLite
writer, a per-call guard whose block names the worker and task, and the usage gate (no new
call after a usage limit; running calls finish).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from adapters.base import AgentEvent, RunResult, Status
from kernel import config
from kernel.guard import Guard, ownership_violations
from kernel.ledger import Ledger
from kernel.tasks import load_task
from kernel.unit import UnitStatus
from kernel.unit_runner import Ctx, UnitStop
from log import store
from log.events import EventLog, read_events


class StubSandbox:
    def __init__(self, work: Path):
        self.work = work

    def executor(self):
        return None


class ParallelEngine:
    """Each call is scripted by its prompt ("W1", "W2", ...): `behave[prompt](spec, emit)`
    may block, touch files, and return a Status."""
    name = "claude"

    def __init__(self, log_dir: Path, behave: dict):
        self.log_dir, self.behave = log_dir, behave
        self.lock = threading.Lock()
        self.running = 0
        self.max_running = 0

    def version(self, executor, cwd):
        return "fake"

    def permission_summary(self, spec):
        return {"allowed": spec.tools}

    def log_path(self, run_id, call_id=None):
        return self.log_dir / run_id / f"{call_id}.claude.jsonl"

    def run(self, spec, executor, on_event=None):
        with self.lock:
            self.running += 1
            self.max_running = max(self.max_running, self.running)
        try:
            raw = self.log_path(spec.run_id, spec.call_id)
            raw.parent.mkdir(parents=True, exist_ok=True)
            raw.write_text(json.dumps({"prompt": spec.prompt}) + "\n", encoding="utf-8")
            emit = on_event
            emit(AgentEvent(type="session_started", summary=spec.prompt, data={"session_id": spec.call_id}))
            status = Status.ok
            for turn in range(2):  # two model turns, each a message then a tool call + result
                emit(AgentEvent(type="message", summary=f"{spec.prompt} turn {turn + 1}", data={"text": "x" * 500}))
                emit(AgentEvent(type="tool_call", summary="Read", data={"tool": "Read", "call_id": f"t{turn}",
                                                                         "input": {"file_path": "a.py"}}))
                emit(AgentEvent(type="tool_result", summary="ok", data={"call_id": f"t{turn}", "is_error": False}))
            fn = self.behave.get(spec.prompt)
            if fn:
                status = fn(spec, emit) or Status.ok
            return RunResult(run_id=spec.run_id, engine="claude", status=status, cost_usd=0.10,
                             tokens={"input_tokens": 100, "output_tokens": 10}, session_id=spec.call_id,
                             log_path=str(raw), model="fake", turns=2, duration_s=0.1,
                             detail="usage limit reached" if status == Status.usage_limited else None)
        finally:
            with self.lock:
                self.running -= 1


@pytest.fixture
def ctx_env(tmp_path, monkeypatch):
    watched = tmp_path / "watched"
    watched.mkdir()
    (watched / "keep.txt").write_text("untouched")
    work = tmp_path / "work"
    work.mkdir()

    def make(behave: dict, budget_usd: float = 1.0) -> tuple[Ctx, ParallelEngine]:
        eng = ParallelEngine(tmp_path / "raw", behave)
        log = EventLog(tmp_path / "run.events.jsonl", "run-1", "claude")
        log.unit_id = "u-run-1"
        ctx = Ctx(task=load_task("demo-01"), run_id="run-1", unit_id="u-run-1", log=log,
                  sandbox=StubSandbox(work), ledger=Ledger(budget_usd=budget_usd, budget_turns=None, budget_s=None),
                  guard=Guard([watched]), run_dir=tmp_path, options={"goal": "g"}, engines={"claude": eng})
        return ctx, eng
    make.watched, make.work = watched, work
    return make


def run_parallel(ctx: Ctx, names: list[str], share: float = 0.2) -> dict:
    """Start one worker call per name on its own thread; return name -> (call, result) or exception."""
    out: dict = {}

    def go(name: str) -> None:
        try:
            out[name] = ctx.call("work", "worker", name, schema=None, workdir=ctx.sandbox.work,
                                 reserve_usd=share, reserve_turns=None, task_id=f"T{name[1:]}", worker=name)
        except Exception as e:  # noqa: BLE001
            out[name] = e
    threads = [threading.Thread(target=go, args=(n,)) for n in names]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return out


def overlap(n: int):
    """A behaviour that waits until n calls are inside the engine at once (proves real overlap)."""
    barrier = threading.Barrier(n, timeout=10)
    return lambda spec, emit: barrier.wait() and None


# --- the event log: one writer, per-call views -------------------------------------------

def test_three_parallel_workers_write_one_clean_log(ctx_env):
    wait = overlap(3)
    ctx, eng = ctx_env({"W1": wait, "W2": wait, "W3": wait})
    out = run_parallel(ctx, ["W1", "W2", "W3"])
    assert all(not isinstance(v, Exception) for v in out.values()), out
    assert eng.max_running == 3

    lines = ctx.log.path.read_text(encoding="utf-8").splitlines()
    events = read_events(ctx.log.path)
    assert len(events) == len(lines)  # every line parses: nothing torn or mixed
    assert [e.seq for e in events] == list(range(len(events)))  # gap-free, in file order

    for name in ("W1", "W2", "W3"):
        call, _res = out[name]
        mine = [e for e in events if e.call_id == call.call_id]
        assert {e.worker for e in mine} == {name} and {e.task_id for e in mine} == {f"T{name[1:]}"}
        assert [e.type for e in mine][0] == "call_started" and mine[-1].type == "call_finished"
        # each call counts its own turns, however the lines interleave with the others
        assert [e.turn for e in mine if e.type == "message"] == [1, 2]
        # each call has its own raw log
        assert json.loads(Path(call.raw_log).read_text(encoding="utf-8"))["prompt"] == name
    assert len({out[n][0].raw_log for n in out}) == 3


# --- the ledger: reserve / settle ---------------------------------------------------------

def test_ledger_reservations_never_overcommit_under_threads():
    led = Ledger(budget_usd=1.0, budget_turns=None, budget_s=None)
    got: list = []
    start = threading.Barrier(50)

    def grab(i: int) -> None:
        start.wait()
        held, refused = led.reserve(f"c{i}", 0.05)
        got.append(held)
    threads = [threading.Thread(target=grab, args=(i,)) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(1 for g in got if g) == 20  # exactly $1.00 of $0.05 shares, never more
    assert led.left_usd() == pytest.approx(0.0)
    for k in list(led.reserved):
        led.settle(k, "work", 0.01, None, 1)
    assert led.reserved == {} and led.spent_usd == pytest.approx(0.20) and led.spent_turns == 20


def test_a_running_calls_share_counts_as_spent_for_the_others(ctx_env):
    gate = threading.Event()
    inside = threading.Barrier(3, timeout=10)  # W1, W2 and the test thread

    def hold(spec, emit):
        inside.wait()
        gate.wait(10)
    ctx, _eng = ctx_env({"W1": hold, "W2": hold}, budget_usd=1.0)
    out: dict = {}
    threads = [threading.Thread(target=lambda n=n: out.setdefault(n, ctx.call(
        "work", "worker", n, schema=None, workdir=ctx.sandbox.work, reserve_usd=0.45, task_id="T", worker=n)))
        for n in ("W1", "W2")]
    for t in threads:
        t.start()
    inside.wait()  # both are running, holding $0.90 between them
    with pytest.raises(UnitStop) as stop:
        ctx.call("work", "worker", "W3", schema=None, workdir=ctx.sandbox.work, reserve_usd=0.45, task_id="T3",
                 worker="W3")
    assert stop.value.status == UnitStatus.over_budget  # only $0.10 left, and W3 must not wait for it
    gate.set()
    for t in threads:
        t.join(10)
    assert ctx.ledger.reserved == {} and ctx.ledger.spent_usd == pytest.approx(0.20)
    block = next(e for e in read_events(ctx.log.path) if e.type == "guard_blocked")
    assert block.worker == "W3" and "held by running calls" in block.data["reason"]
    # the spec each running worker got was its share, not the whole budget
    started = [e for e in read_events(ctx.log.path) if e.type == "call_started"]
    assert {e.data["budget_left_usd"] for e in started} == {0.45}


# --- the guard: per call, names the worker and task -------------------------------------

def test_outside_write_is_blocked_and_names_the_worker_and_task(ctx_env):
    together = threading.Barrier(3, timeout=10)
    written = threading.Event()

    def watch(spec, emit):  # running while W2 escapes, and still running after
        written.wait(10)
        together.wait()

    def escape(spec, emit):
        (ctx_env.watched / "escaped.txt").write_text("hi")
        written.set()
        together.wait()
    ctx, _ = ctx_env({"W1": watch, "W2": escape, "W3": watch})
    out = run_parallel(ctx, ["W1", "W2", "W3"])
    blocks = [e for e in read_events(ctx.log.path) if e.type == "guard_blocked"]
    assert blocks and all(isinstance(out[b.worker], UnitStop) for b in blocks)
    w2 = next(b for b in blocks if b.worker == "W2")
    assert w2.task_id == "T2" and "escaped.txt" in " ".join(w2.data["problems"])
    assert "W2" in w2.summary
    # a change seen in a shared window says who else was running then
    assert any("also running then" in p for b in blocks for p in b.data["problems"])


def test_ownership_violations_lists_only_files_the_worker_does_not_own():
    before = {"pkg/a.py": "1", "pkg/b.py": "1", "tests/test_a.py": "1"}
    after = {"pkg/a.py": "2", "pkg/b.py": "2", "tests/test_a.py": "2", "pkg/new.py": "x",
             "pkg/__pycache__/a.cpython-312.pyc": "z"}
    assert ownership_violations(before, after, {"./pkg/a.py", "tests/test_a.py"}) == [
        "changed pkg/b.py", "created pkg/new.py"]
    assert ownership_violations(before, {k: v for k, v in before.items() if k != "pkg/b.py"}, ["pkg/a.py"]) == [
        "deleted pkg/b.py"]


# --- the usage gate --------------------------------------------------------------------

def test_usage_limit_stops_new_calls_but_lets_running_ones_finish(ctx_env):
    w1_done = threading.Event()

    def limited(spec, emit):
        return Status.usage_limited

    def slow(spec, emit):
        w1_done.wait(10)  # still running when W1 hits the limit
    ctx, _ = ctx_env({"W1": limited, "W2": slow})
    out: dict = {}
    t2 = threading.Thread(target=lambda: out.setdefault("W2", ctx.call(
        "work", "worker", "W2", schema=None, workdir=ctx.sandbox.work, reserve_usd=0.2, task_id="T2", worker="W2")))
    t2.start()
    with pytest.raises(UnitStop) as stop:
        ctx.call("work", "worker", "W1", schema=None, workdir=ctx.sandbox.work, reserve_usd=0.2, task_id="T1",
                 worker="W1")
    assert stop.value.status == UnitStatus.usage_limited and not ctx.gate.is_open()
    w1_done.set()
    t2.join(10)
    assert out["W2"][1].status == Status.ok  # the running call was not killed
    with pytest.raises(UnitStop) as stop3:
        ctx.call("work", "worker", "W3", schema=None, workdir=ctx.sandbox.work, reserve_usd=0.2, task_id="T3",
                 worker="W3")
    assert stop3.value.status == UnitStatus.usage_limited
    events = read_events(ctx.log.path)
    assert not any(e.type == "call_started" and e.worker == "W3" for e in events)  # never started
    block = next(e for e in events if e.type == "guard_blocked" and e.worker == "W3")
    assert block.data["kind"] == "usage"
    assert ctx.ledger.reserved == {}


# --- one SQLite writer -----------------------------------------------------------------

def test_parallel_indexing_never_hits_a_locked_database(tmp_path):
    paths = []
    for i in range(6):
        log = EventLog(tmp_path / f"r{i}.events.jsonl", f"r{i}", "claude")
        log.ours("run_started", "x", header={"task": "demo-01"})
        for _ in range(200):
            log.ours("check_result", "c", name="x", passed=True, detail="")
        log.ours("run_finished", "done", status="done")
        paths.append(log.path)
    db = tmp_path / "index.sqlite"
    errors: list = []

    def index(p):
        try:
            con = store.connect(db)
            try:
                store.index_run(con, p)
            finally:
                con.close()
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=index, args=(p,)) for p in paths]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    con = store.connect(db)
    assert {r["run_id"] for r in con.execute("SELECT run_id FROM runs")} == {f"r{i}" for i in range(6)}
    assert con.execute("SELECT COUNT(*) FROM events_index").fetchone()[0] == 6 * 202
