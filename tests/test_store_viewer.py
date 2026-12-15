"""Event log -> SQLite index -> reindex, and the viewer's rendering, using replayed real streams."""

import sqlite3

from adapters.claude_cli import ClaudeEngine
from adapters.base import RunSpec
from log import store
from log.events import EventLog, follow_events, read_events
from tests.fakes import FakeExecutor, FakeProc, sample_lines
from viewer.show import render

RID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def fake_run(logs):
    log = EventLog(logs / f"{RID}.events.jsonl", RID, "claude")
    log.ours("run_started", "demo", header={"task": "demo-01", "role": "worker", "engine": "claude",
                                           "cli_version": "2.1.346", "permission": {"mode": "dontAsk"},
                                           "executor": "local", "attempt": 1})
    log.ours("sandbox_created", "local")
    eng = ClaudeEngine(log_dir=logs, binary="fake-claude.exe")
    spec = RunSpec(run_id=RID, engine="claude", prompt="p", role_prompt="r", workdir=".", timeout_s=30)
    res = eng.run(spec, FakeExecutor(FakeProc(sample_lines("sample_claude_worker_stream.jsonl"))), log.agent)
    log.ours("run_finished", res.status.value, status=res.status.value, model=res.model, cost_usd=res.cost_usd,
             tokens=res.tokens, turns=res.turns, duration_s=res.duration_s)
    log.ours("freeze_done", "1 files", files_changed=1, lines_added=1, lines_deleted=1)
    log.ours("tests_checked", "3/3", total=3, passed=3, failed=0, errors=0, skipped=0, exit_code=0, cases=[])
    log.ours("run_closed", "ok")
    return log.path


def test_index_and_reindex_give_same_rows(tmp_path):
    path = fake_run(tmp_path)
    db = tmp_path / "index.sqlite"
    con = store.connect(db)
    store.index_run(con, path)
    before = [dict(r) for r in con.execute("SELECT * FROM runs")]
    n_events = con.execute("SELECT count(*) FROM events_index").fetchone()[0]
    con.close()
    assert before[0]["status"] == "ok" and before[0]["model"] == "claude-sonnet-5-5"
    assert before[0]["tests_passed"] == 3 and before[0]["turns"] == 5

    db.unlink()
    assert store.reindex(db, tmp_path) == 1
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    assert [dict(r) for r in con.execute("SELECT * FROM runs")] == before
    assert con.execute("SELECT count(*) FROM events_index").fetchone()[0] == n_events


def tree_run(logs, rid="ffffffff-0000-0000-0000-000000000001"):
    """A Stage 3/4-shaped log: root unfolds into two children, one child unfolds again (a
    grandchild), and one child restarts (a second unit_started for the same unit)."""
    log = EventLog(logs / f"{rid}.events.jsonl", rid, "claude")
    log.ours("run_started", "demo", header={"task": "demo-11", "role": "worker", "engine": "claude", "attempt": 1})
    root = log.for_unit("u-root", None)
    root.ours("unit_started", "u-root", unit_id="u-root", parent_unit_id=None, goal="g", budget={})
    root.ours("work_mode_chosen", "unfold", mode="unfold", reason="too big", requested="auto", inputs={})
    for cid in ("u-root.a", "u-root.b"):
        log.for_unit(cid, "u-root").ours("unit_started", cid, unit_id=cid, parent_unit_id="u-root", depth=1, goal="c")
        # a child's own work-mode decision must not change the run's (the root's) work mode
        log.for_unit(cid, "u-root").ours("work_mode_chosen", "execute", mode="execute", reason="", requested="auto",
                                         inputs={})
    log.for_unit("u-root.a", "u-root").ours("unit_started", "again", unit_id="u-root.a", parent_unit_id="u-root",
                                             depth=1, goal="c")
    # an older log without `depth`: it is counted from the parent chain
    log.for_unit("u-root.b.x", "u-root.b").ours("unit_started", "x", unit_id="u-root.b.x", parent_unit_id="u-root.b",
                                                 goal="gc")
    log.ours("run_closed", "ok")
    return log.path


def test_run_rows_carry_the_tree_shape_and_reindex_rebuilds_it(tmp_path):
    path = tree_run(tmp_path)
    plain = fake_run(tmp_path)
    db = tmp_path / "index.sqlite"
    con = store.connect(db)
    store.index_run(con, path)
    store.index_run(con, plain)
    rows = {r["task"]: r for r in store.list_runs(con)}
    con.close()
    assert (rows["demo-11"]["work_mode"], rows["demo-11"]["units"], rows["demo-11"]["depth"]) == ("unfold", 4, 2)
    assert rows["demo-01"]["units"] is None and rows["demo-01"]["depth"] is None  # plain run: no tree
    assert store.reindex(db, tmp_path) == 2
    con = store.connect(db)
    again = {r["task"]: r for r in store.list_runs(con)}
    con.close()
    assert again == rows


def test_a_unit_run_costs_its_whole_tree_not_the_roots_calls(tmp_path):
    rid = "ffffffff-0000-0000-0000-000000000002"
    log = EventLog(tmp_path / f"{rid}.events.jsonl", rid, "claude")
    log.ours("run_started", "demo", header={"task": "demo-11", "role": "worker", "engine": "claude", "attempt": 1})
    log.ours("run_finished", "failed", status="failed", mode="unit", cost_usd=0.315,
             ledger={"budget_usd": 12.0, "spent_usd": 0.74})
    log.ours("run_closed", "ok")
    con = store.connect(tmp_path / "index.sqlite")
    store.index_run(con, log.path)
    [row] = store.list_runs(con)
    con.close()
    assert row["cost_usd"] == 0.74


def test_an_older_index_gains_the_tree_columns(tmp_path):
    db = tmp_path / "index.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, task TEXT, status TEXT)")
    con.execute("INSERT INTO runs VALUES ('r1', 'demo-01', 'ok')")
    con.commit()
    con.close()
    con = store.connect(db)
    row = dict(con.execute("SELECT * FROM runs").fetchone())
    con.close()
    assert row["status"] == "ok" and row["units"] is None and row["depth"] is None


def test_render_fits_on_one_screen(tmp_path):
    lines = render(read_events(fake_run(tmp_path)))
    text = "\n".join(lines)
    assert len(lines) <= 40
    assert "demo-01" in text and "claude-sonnet-5-5" in text and "status  ok" in text
    assert "Edit m.py" in text and "denied Bash" in text and "turns 5" in text
    assert all(len(line) <= 110 for line in lines)


def test_follow_reads_until_run_closed(tmp_path):
    path = fake_run(tmp_path)
    got = list(follow_events(path, poll_s=0.01, idle_timeout_s=2))
    assert got[-1].type == "run_closed" and len(got) == len(read_events(path))


def test_live_tail_survives_a_split_multibyte_character_and_torn_lines(tmp_path):
    from log.events import Tail, read_events
    from log.events import EventLog
    p = tmp_path / "r.events.jsonl"
    log = EventLog(p, "r", "claude")
    log.ours("run_started", "a · b → c")
    data = p.read_bytes()
    p.write_bytes(b"")
    tail = Tail(p)
    cut = data.index("·".encode()) + 1  # in the middle of the 2-byte character
    with open(p, "ab") as f:
        f.write(data[:cut])
    assert tail.read_new() == []
    with open(p, "ab") as f:
        f.write(data[cut:])
        f.write(b'{"seq": 1, "torn')  # a writer that died mid-line
    evs = tail.read_new()
    assert [e.summary for e in evs] == ["a · b → c"]
    assert [e.summary for e in read_events(p)] == ["a · b → c"]  # replay skips the torn line too
