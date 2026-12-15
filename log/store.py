"""SQLite index of runs. Disposable: `vsm reindex` rebuilds it from the JSONL logs alone.

The source of truth is var/logs/<run_id>.events.jsonl (our events carry the run
header and outcome; agent events are deterministic translations of the raw engine
file next to it). Nothing is ever written ONLY to SQLite.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from log.events import Event, read_events
from log.units import fold_unit

# Columns added after Stage 0: an older index.sqlite gets them on connect (or run `vsm reindex`).
_ADDED = {"runs": ["mode TEXT", "unit_id TEXT", "calls INTEGER", "budget_usd REAL", "rework_rounds INTEGER",
                   "audit_passed INTEGER", "title TEXT", "work_mode TEXT", "tasks INTEGER", "workers INTEGER",
                   "parallel_gain REAL", "manager_ratio REAL", "load_json TEXT", "units INTEGER", "depth INTEGER",
                   "systems TEXT"],
          "events_index": ["call_id TEXT", "unit_id TEXT", "task_id TEXT", "worker TEXT"]}

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    task TEXT, role TEXT, engine TEXT, model TEXT, status TEXT,
    started_at TEXT, finished_at TEXT, duration_s REAL,
    cost_usd REAL, input_tokens INTEGER, output_tokens INTEGER, turns INTEGER,
    files_changed INTEGER, lines_added INTEGER, lines_deleted INTEGER,
    tests_passed INTEGER, tests_failed INTEGER, tests_total INTEGER,
    cli_version TEXT, attempt INTEGER, retry_of TEXT,
    raw_log TEXT, events_log TEXT, header TEXT,
    mode TEXT, unit_id TEXT, calls INTEGER, budget_usd REAL, rework_rounds INTEGER, audit_passed INTEGER,
    title TEXT, work_mode TEXT, tasks INTEGER, workers INTEGER, parallel_gain REAL, manager_ratio REAL, load_json TEXT,
    units INTEGER, depth INTEGER, systems TEXT
);
CREATE TABLE IF NOT EXISTS calls (
    run_id TEXT, call_id TEXT, unit_id TEXT, purpose TEXT, round INTEGER, role TEXT, engine TEXT,
    model TEXT, session_id TEXT, status TEXT, cost_usd REAL, input_tokens INTEGER, output_tokens INTEGER,
    turns INTEGER, duration_s REAL, raw_log TEXT, started_at TEXT,
    PRIMARY KEY (run_id, call_id)
);
CREATE TABLE IF NOT EXISTS events_index (
    run_id TEXT, seq INTEGER, time TEXT, src TEXT, type TEXT, turn INTEGER, summary TEXT,
    call_id TEXT, unit_id TEXT, task_id TEXT, worker TEXT,
    PRIMARY KEY (run_id, seq)
);
CREATE INDEX IF NOT EXISTS events_by_type ON events_index(type);
"""


# One SQLite writer per process: parallel workers (and the UI's refresh thread) queue here
# instead of racing for SQLite's file lock. Across processes, connect()'s timeout waits.
_WRITE_LOCK = threading.RLock()


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Several writers (the kernel, the UI's refresh) may index at once: wait for the lock.
    con = sqlite3.connect(db_path, timeout=30)
    con.row_factory = sqlite3.Row
    with _WRITE_LOCK:
        con.executescript(SCHEMA)
        for table, cols in _ADDED.items():
            have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
            for col in cols:
                if col.split()[0] not in have:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        con.commit()
    return con


def summarize(events: list[Event]) -> dict:
    """Fold a run's events into one `runs` row."""
    row: dict = {}
    first_ts = None
    for ev in events:
        d = ev.data
        if ev.type == "run_started":
            h = d.get("header", {})
            first_ts = ev.time
            row.update(run_id=ev.run_id, task=h.get("task"), role=h.get("role"), engine=ev.engine,
                       model=h.get("model_requested"), started_at=ev.time, cli_version=h.get("cli_version"),
                       attempt=h.get("attempt"), retry_of=h.get("retry_of"),
                       raw_log=h.get("raw_log"), events_log=h.get("events_log"), header=json.dumps(h))
        elif ev.type == "session_started" and d.get("model"):
            row["model"] = d["model"]  # the full name the engine actually used
        elif ev.type == "run_finished":
            # A unit run's cost_usd counts the root's own calls; its ledger counts the whole tree.
            spent = (d.get("ledger") or {}).get("spent_usd")
            row.update(status=d.get("status"), finished_at=ev.time,
                       cost_usd=spent if spent is not None else d.get("cost_usd"),
                       turns=d.get("turns"), duration_s=d.get("duration_s"))
            tok = d.get("tokens") or {}
            row.update(input_tokens=tok.get("input_tokens"), output_tokens=tok.get("output_tokens"))
            if d.get("model"):
                row["model"] = d["model"]
        elif ev.type == "freeze_done":
            row.update(files_changed=d.get("files_changed"), lines_added=d.get("lines_added"),
                       lines_deleted=d.get("lines_deleted"))
        elif ev.type == "tests_checked":
            row.update(tests_passed=d.get("passed"), tests_failed=(d.get("failed") or 0) + (d.get("errors") or 0),
                       tests_total=d.get("total"))
    if "run_id" not in row and events:
        row.update(run_id=events[0].run_id, engine=events[0].engine, started_at=first_ts or events[0].time)
    unit = fold_unit(events)
    row["mode"] = "unit" if unit else "plain"
    # What to call the run in lists: a free-text goal's first line, else the demo task id.
    header = json.loads(row.get("header") or "{}")
    row["title"] = header.get("title") or row.get("task")
    if unit:
        row.update(unit_id=unit["unit_id"], calls=len(unit["calls"]), budget_usd=(unit["budget"] or {}).get("budget_usd"),
                   rework_rounds=unit["rework_rounds"],
                   audit_passed=(int(unit["verdicts"][-1]["passed"]) if unit["verdicts"] else None),
                   work_mode=(unit.get("work_mode") or {}).get("mode") or "execute")
        load = unit.get("load")
        if load:  # Stage 2: the load meter, in the index for charts across runs
            row.update(tasks=len(unit["tasks"]), workers=len({l["worker"] for l in unit["lanes"]}),
                       parallel_gain=load.get("parallel_gain"), manager_ratio=load.get("manager_ratio"),
                       load_json=json.dumps({k: v for k, v in load.items() if k != "series"}))
        row.update(tree_shape(events))
        row["systems"] = json.dumps(systems_seen(events))
        if unit["status"] == "running" and row.get("status"):
            row["status"] = None  # resumed after a needs_human pause: running again
    return row


SYSTEMS = ("S5", "S4", "S3", "S3*", "S2", "S1", "alarm")


def systems_seen(events: list[Event]) -> list[str]:
    """One mode: the VSM systems active in a run (the run card's glyph). Same mapping as the UI's
    lib/stag.ts: an event's own data.s, else its type, else its call's purpose."""
    from log.events import PURPOSE_VSM, VSM_OF
    seen = set()
    for ev in events:
        if ev.src != "ours":
            continue
        s = ev.data.get("s") if isinstance(ev.data.get("s"), str) else None
        s = s or VSM_OF.get(ev.type) or (PURPOSE_VSM.get(ev.data.get("purpose")) if ev.type == "call_started" else None)
        if s:
            seen.add("alarm" if s == "algedonic" else s)
    return [s for s in SYSTEMS if s in seen]


def tree_shape(events: list[Event]) -> dict:
    """The run tree at a glance: how many distinct units started, and the deepest one
    (the root is depth 0, its children 1, as in kernel/tree.py)."""
    parents: dict[str, str | None] = {}
    depths: dict[str, int] = {}
    for ev in events:
        if ev.type != "unit_started":
            continue
        uid = ev.data.get("unit_id") or ev.unit_id
        if not uid:
            continue
        parents.setdefault(uid, ev.data.get("parent_unit_id") or ev.parent_unit_id)
        if isinstance(ev.data.get("depth"), int):
            depths[uid] = ev.data["depth"]

    def depth(uid: str, seen: frozenset = frozenset()) -> int:
        if uid in depths:
            return depths[uid]
        parent = parents.get(uid)
        if not parent or parent in seen:
            return 0
        return depth(parent, seen | {uid}) + 1  # older logs: count the parent chain

    if not parents:
        return {"units": None, "depth": None}
    return {"units": len(parents), "depth": max(depth(u) for u in parents)}


def call_rows(events: list[Event]) -> list[tuple]:
    unit = fold_unit(events)
    if not unit:
        return []
    rows = []
    for c in unit["calls"]:
        tok = c.get("tokens") or {}
        rows.append((events[0].run_id, c["call_id"], unit["unit_id"], c["purpose"], c["round"], c["role"], c["engine"],
                     c.get("model"), c.get("session_id"), c.get("status"), c.get("cost_usd"), tok.get("input_tokens"),
                     tok.get("output_tokens"), c.get("turns"), c.get("duration_s"), c.get("raw_log"), c.get("started_at")))
    return rows


def index_run(con: sqlite3.Connection, events_path: Path) -> str | None:
    events = read_events(events_path)
    if not events:
        return None
    row = summarize(events)
    with _WRITE_LOCK, con:  # one transaction: on any error it is rolled back, so no lock is left behind
        _write_run(con, row, events)
    return row["run_id"]


def _write_run(con: sqlite3.Connection, row: dict, events: list[Event]) -> None:
    cols = ",".join(row)
    con.execute(f"INSERT OR REPLACE INTO runs ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    con.execute("DELETE FROM events_index WHERE run_id = ?", (row["run_id"],))
    con.executemany("INSERT INTO events_index (run_id, seq, time, src, type, turn, summary, call_id, unit_id, task_id, "
                    "worker) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [(e.run_id, e.seq, e.time, e.src, e.type, e.turn, e.summary, e.call_id, e.unit_id, e.task_id,
                      e.worker) for e in events])
    con.execute("DELETE FROM calls WHERE run_id = ?", (row["run_id"],))
    con.executemany("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", call_rows(events))


def list_runs(con: sqlite3.Connection, *, task: str | None = None, status: str | None = None,
              q: str | None = None, limit: int = 500) -> list[dict]:
    """Newest first. `status='running'` means no outcome recorded yet."""
    where, args = [], []
    if task:
        where.append("task = ?")
        args.append(task)
    if status == "running":
        where.append("status IS NULL")
    elif status:
        where.append("status = ?")
        args.append(status)
    if q:
        where.append("(run_id LIKE ? OR task LIKE ? OR model LIKE ? OR role LIKE ? OR engine LIKE ? OR title LIKE ?)")
        args += [f"%{q}%"] * 6
    sql = "SELECT * FROM runs" + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY started_at DESC LIMIT ?"
    rows = [dict(r) for r in con.execute(sql, [*args, limit])]
    for r in rows:  # stored as JSON text; the API gives the list
        r["systems"] = json.loads(r["systems"]) if r.get("systems") else None
    return rows


def reindex(db_path: Path, logs_dir: Path) -> int:
    """Drop and rebuild everything from the JSONL files."""
    if db_path.exists():
        db_path.unlink()
    con = connect(db_path)
    n = sum(1 for p in sorted(logs_dir.glob("*.events.jsonl")) if index_run(con, p))
    con.close()
    return n
